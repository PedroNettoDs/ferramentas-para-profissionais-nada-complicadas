#!/usr/bin/env python3
"""Instala o Windows numa partição de um disco real, pelo virt-manager.

O instalador do Windows roda numa máquina virtual (libvirt/QEMU com UEFI,
Secure Boot e TPM 2.0 emulados) que recebe o disco físico inteiro. Você
escolhe a partição de destino, o script pode formatá-la e, no instalador, você
instala o Windows nela. Na primeira reinicialização você desliga a VM e termina
a instalação no PC de verdade. Passo a passo completo: windows/README.md.

Uso:
    python3 instalar_windows_vm.py                 # modo guiado (pergunta tudo)
    python3 instalar_windows_vm.py --iso Win11.iso --particao /dev/sdb3
    python3 instalar_windows_vm.py --verificar     # só confere dependências e lista os discos
    python3 instalar_windows_vm.py --remover       # apaga a VM (o disco não é tocado)

Antes de qualquer alteração o script mostra e pede confirmação da ISO e da
partição. Discos com o Linux em uso são bloqueados. Só usa a biblioteca padrão,
então roda direto, sem ambiente virtual.
Requer: virt-manager, virt-install, libvirt, QEMU/KVM, OVMF, swtpm e acl
(e ntfs-3g para formatar). Se faltar algo, o script mostra como instalar.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CONEXAO = "qemu:///system"
NOME_VM_PADRAO = "instalador-windows"
GUID_ESP = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
PONTOS_DO_SISTEMA = ("/", "/boot", "/boot/efi", "/efi", "/usr", "/var", "/home")
DIRS_FIRMWARE = ("/usr/share/qemu/firmware", "/etc/qemu/firmware")
TIPOS_EMPILHADOS = ("crypt", "lvm", "dm", "md", "raid0", "raid1", "raid4", "raid5",
                    "raid6", "raid10")
COLUNAS_LSBLK = ["NAME", "PATH", "SIZE", "TYPE", "FSTYPE", "LABEL", "UUID", "PARTTYPE",
                 "PARTTYPENAME", "PTTYPE", "MODEL", "MOUNTPOINT"]

GUIAS_INSTALACAO = {
    "debian": "sudo apt install virt-manager virtinst qemu-system-x86 libvirt-daemon-system "
              "ovmf swtpm swtpm-tools acl ntfs-3g",
    "fedora": "sudo dnf install virt-manager virt-install libvirt qemu-kvm edk2-ovmf "
              "swtpm swtpm-tools acl ntfsprogs",
    "arch": "sudo pacman -S --needed virt-manager virt-install libvirt qemu-desktop "
            "edk2-ovmf swtpm dnsmasq acl ntfs-3g",
    "suse": "sudo zypper install virt-manager virt-install libvirt qemu-x86 "
            "qemu-ovmf-x86_64 swtpm acl ntfs-3g",
}


# ---------------------------------------------------------------- utilidades

def titulo(texto):
    print(f"\n=== {texto} ===")


def ok(texto):
    print(f"  [ok] {texto}")


def aviso(texto):
    print(f"  [!]  {texto}")


def falhar(texto):
    print(f"\nERRO: {texto}", file=sys.stderr)
    sys.exit(1)


def rodar(cmd, verificar=True):
    """Executa um comando sem interação e devolve stdout/stderr em texto (em inglês)."""
    return subprocess.run(cmd, check=verificar, text=True, capture_output=True,
                          env={**os.environ, "LC_ALL": "C"})


def rodar_interativo(cmd):
    """Executa um comando mostrando a saída (e o pedido de senha do sudo, se houver)."""
    return subprocess.run(cmd).returncode


def perguntar(texto, padrao=""):
    sufixo = f" [{padrao}]" if padrao else ""
    try:
        resposta = input(f"{texto}{sufixo}: ").strip()
    except EOFError:
        falhar("a entrada foi encerrada; rode o script num terminal interativo.")
    return resposta or padrao


def confirmar(texto, padrao_sim=False):
    resposta = perguntar(f"{texto} ({'S/n' if padrao_sim else 's/N'})").lower()
    if not resposta:
        return padrao_sim
    return resposta in ("s", "sim", "y", "yes")


def tamanho_legivel(n):
    n = float(n or 0)
    for unidade in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unidade == "TiB":
            break
        n /= 1024
    texto = f"{int(n)} B" if unidade == "B" else f"{n:.1f} {unidade}"
    return texto.replace(".", ",")


# ------------------------------------------------------------- dependências

def ler_os_release():
    dados = {}
    try:
        for linha in Path("/etc/os-release").read_text().splitlines():
            if "=" in linha:
                chave, valor = linha.split("=", 1)
                dados[chave] = valor.strip().strip('"')
    except OSError:
        pass
    return dados


def familia_da_distro():
    dados = ler_os_release()
    ids = f"{dados.get('ID', '')} {dados.get('ID_LIKE', '')}".lower()
    nome = dados.get("PRETTY_NAME") or dados.get("ID") or "Linux"
    for familia, chaves in (("debian", ("debian", "ubuntu")),
                            ("fedora", ("fedora", "rhel", "centos")),
                            ("arch", ("arch",)),
                            ("suse", ("suse",))):
        if any(chave in ids for chave in chaves):
            return familia, nome
    return None, nome


def firmware_secure_boot():
    """Nome do firmware UEFI x86_64 com Secure Boot e chaves da Microsoft, se houver."""
    for pasta in map(Path, DIRS_FIRMWARE):
        if not pasta.is_dir():
            continue
        for arquivo in sorted(pasta.glob("*.json")):
            try:
                descricao = json.loads(arquivo.read_text())
            except (OSError, ValueError):
                continue
            recursos = set(descricao.get("features", []))
            arquiteturas = {alvo.get("architecture") for alvo in descricao.get("targets", [])}
            if ("uefi" in descricao.get("interface-types", [])
                    and "x86_64" in arquiteturas
                    and {"secure-boot", "enrolled-keys"} <= recursos):
                return arquivo.name
    return None


def mostrar_guia_instalacao(faltando):
    familia, nome = familia_da_distro()
    print("\nFalta instalar ou ativar:")
    for item in faltando:
        print(f"  - {item}")
    print(f"\nComo resolver ({nome}):\n")
    if familia:
        print(f"  1. Instale os pacotes:\n     {GUIAS_INSTALACAO[familia]}\n")
    else:
        print("  1. Instale pelo gerenciador de pacotes da sua distro: virt-manager,\n"
              "     virt-install, libvirt, QEMU/KVM, OVMF (edk2), swtpm, acl e ntfs-3g.\n")
    print("  2. Ligue o serviço do libvirt:\n"
          "     sudo systemctl enable --now libvirtd\n")
    print("  3. Coloque seu usuário no grupo libvirt e depois saia e entre de novo na sessão:\n"
          "     sudo usermod -aG libvirt $USER\n")
    print("  4. Se o /dev/kvm não existir, ative a virtualização na BIOS/UEFI do PC\n"
          "     (AMD-V/SVM nos AMD, Intel VT-x nos Intel).\n")
    print("Depois rode este script de novo. Guia completo: windows/README.md")


def verificar_dependencias():
    titulo("Conferindo o que é necessário na máquina")
    faltando = []
    for comando, descricao in (("virt-manager", "virt-manager (interface gráfica)"),
                               ("virt-install", "virt-install (cria a VM)"),
                               ("virsh", "virsh (libvirt)"),
                               ("swtpm", "swtpm (TPM 2.0 emulado)"),
                               ("setfacl", "setfacl (pacote acl)"),
                               ("lsblk", "lsblk (util-linux)"),
                               ("findmnt", "findmnt (util-linux)")):
        if shutil.which(comando):
            ok(descricao)
        else:
            faltando.append(descricao)

    if Path("/dev/kvm").exists():
        ok("KVM (/dev/kvm)")
    else:
        faltando.append("KVM: /dev/kvm não existe (virtualização desativada na BIOS/UEFI?)")

    firmware = firmware_secure_boot()
    if firmware:
        ok(f"firmware UEFI com Secure Boot ({firmware})")
    else:
        faltando.append("OVMF/edk2 com Secure Boot e chaves da Microsoft")

    if shutil.which("virsh"):
        if rodar(["virsh", "-c", CONEXAO, "uri"], verificar=False).returncode == 0:
            ok(f"acesso ao libvirt ({CONEXAO})")
        else:
            faltando.append("acesso ao libvirt (serviço parado ou usuário fora do grupo libvirt)")

    if shutil.which("mkfs.ntfs"):
        ok("mkfs.ntfs (formatação em NTFS)")
    else:
        aviso("mkfs.ntfs não encontrado (ntfs-3g): a formatação fica para o instalador do Windows")

    if faltando:
        mostrar_guia_instalacao(faltando)
        sys.exit(1)


def verificar_modo_do_pc(interativo=True):
    if Path("/sys/firmware/efi").is_dir():
        ok("PC iniciado em modo UEFI")
        return
    aviso("este PC foi iniciado em modo BIOS/Legacy. O Windows será instalado em modo UEFI")
    aviso("e só vai dar boot se o PC também iniciar em UEFI.")
    if interativo and not confirmar("Continuar mesmo assim?"):
        falhar("cancelado.")


# --------------------------------------------------------------------- ISO

def rotulo_da_iso(caminho):
    try:
        with open(caminho, "rb") as arquivo:
            arquivo.seek(16 * 2048)
            bloco = arquivo.read(2048)
    except OSError:
        return None
    if bloco[1:6] != b"CD001":
        return None
    return bloco[40:72].decode("ascii", "replace").strip() or None


def escolher_iso(iso_inicial):
    titulo("ISO do Windows")
    pendente = iso_inicial
    while True:
        bruto = pendente or perguntar("Caminho da ISO do Windows")
        pendente = None
        if not bruto:
            continue
        iso = Path(os.path.expandvars(bruto.strip().strip("'\""))).expanduser().resolve()
        if not iso.is_file():
            aviso(f"arquivo não encontrado: {iso}")
            continue
        if "," in str(iso):
            aviso("o caminho da ISO não pode ter vírgula (o virt-install não aceita); renomeie a pasta ou o arquivo.")
            continue
        rotulo = rotulo_da_iso(iso)
        print(f"\n  Arquivo : {iso}")
        print(f"  Tamanho : {tamanho_legivel(iso.stat().st_size)}")
        print(f"  Rótulo  : {rotulo or '(não é uma imagem ISO 9660 reconhecida)'}")
        if not rotulo:
            aviso("esse arquivo não parece uma ISO de instalação.")
        elif not re.search(r"X64FRE|ARM64FRE|WIN", rotulo, re.IGNORECASE):
            aviso("o rótulo não parece de uma ISO do Windows.")
        if confirmar("Usar esta ISO?"):
            return iso


def conferir_hash(iso, esperado):
    if esperado is None:
        print("\n  Na página de download da Microsoft, a seção 'Verifique seu download' lista o")
        print("  SHA-256 de cada idioma.")
        esperado = perguntar("Cole o SHA-256 para conferir a ISO (Enter para pular)")
    esperado = esperado.strip().lower()
    if not esperado:
        aviso("hash não conferido.")
        return
    if not re.fullmatch(r"[0-9a-f]{64}", esperado):
        falhar("isso não parece um SHA-256 (64 caracteres hexadecimais).")
    soma = hashlib.sha256()
    total = iso.stat().st_size or 1
    lido = 0
    with open(iso, "rb") as arquivo:
        while bloco := arquivo.read(8 * 1024 * 1024):
            soma.update(bloco)
            lido += len(bloco)
            print(f"\r  Calculando o SHA-256... {lido * 100 // total}%", end="", flush=True)
    print()
    if soma.hexdigest() != esperado:
        falhar("o SHA-256 da ISO NÃO confere. Baixe a ISO de novo pelo site da Microsoft.")
    ok("SHA-256 confere: ISO íntegra.")


# ------------------------------------------------------------------- discos

def ler_lsblk(alvo=None):
    """Árvore do lsblk em JSON (tolera versões antigas sem algumas colunas)."""
    colunas = list(COLUNAS_LSBLK)
    while True:
        cmd = ["lsblk", "-J", "-b", "-o", ",".join(colunas)] + ([alvo] if alvo else [])
        resultado = rodar(cmd, verificar=False)
        if resultado.returncode == 0:
            return json.loads(resultado.stdout).get("blockdevices", [])
        desconhecida = re.search(r"unknown column: (\w+)", resultado.stderr)
        if desconhecida and desconhecida.group(1).upper() in colunas:
            colunas.remove(desconhecida.group(1).upper())
            continue
        falhar(f"o lsblk falhou: {resultado.stderr.strip()}")


def caminho(dispositivo):
    return dispositivo.get("path") or f"/dev/{dispositivo['name']}"


def descendentes(dispositivo):
    for filho in dispositivo.get("children") or []:
        yield filho
        yield from descendentes(filho)


def ler_discos():
    return [d for d in ler_lsblk()
            if d.get("type") == "disk" and not d["name"].startswith(("zram", "ram", "loop"))]


def recarregar(disco):
    atual = ler_lsblk(caminho(disco))
    return atual[0] if atual else disco


def discos_de(dispositivo):
    """Discos físicos por trás de um dispositivo (atravessa LUKS, LVM e RAID)."""
    dispositivo = re.sub(r"\[.*\]$", "", dispositivo or "")  # btrfs: /dev/sda2[/@]
    if not dispositivo.startswith("/dev/"):
        return set()
    resultado = rodar(["lsblk", "-s", "-l", "-n", "-p", "-o", "NAME,TYPE", dispositivo],
                      verificar=False)
    discos = set()
    for linha in resultado.stdout.splitlines():
        partes = linha.split()
        if len(partes) >= 2 and partes[-1] == "disk":
            discos.add(os.path.realpath(partes[0]))
    return discos


def discos_do_sistema():
    """Discos que o Linux em execução está usando (raiz, /boot, /home, swap...)."""
    discos = set()
    for ponto in PONTOS_DO_SISTEMA:
        fontes = rodar(["findmnt", "-n", "-o", "SOURCE", "--mountpoint", ponto],
                       verificar=False).stdout.split()
        for fonte in fontes:
            discos |= discos_de(fonte)
    try:
        for linha in Path("/proc/swaps").read_text().splitlines()[1:]:
            fonte = linha.split()[0]
            if fonte.startswith("/dev/") and "zram" not in fonte:
                discos |= discos_de(fonte)
    except OSError:
        pass
    return discos


def disco_do_arquivo(arquivo):
    fonte = rodar(["findmnt", "-n", "-o", "SOURCE", "-T", str(arquivo)], verificar=False).stdout
    return discos_de(fonte.strip())


def montagens(dispositivo):
    return [(caminho(d), d["mountpoint"]) for d in [dispositivo, *descendentes(dispositivo)]
            if d.get("mountpoint")]


def numero_da_particao(particao):
    try:
        return int(Path(f"/sys/class/block/{particao['name']}/partition").read_text())
    except (OSError, ValueError):
        return None


def descrever_particao(particao):
    tipo = particao.get("parttypename") or ""
    rotulo = f'"{particao["label"]}"' if particao.get("label") else ""
    montada = f"montada em {particao['mountpoint']}" if particao.get("mountpoint") else ""
    campos = [caminho(particao), tamanho_legivel(particao.get("size")),
              particao.get("fstype") or "sem sistema de arquivos", rotulo, tipo, montada]
    return "  ".join(c for c in campos if c)


def listar_particoes(discos, bloqueados):
    """Mostra discos e partições; devolve a lista numerada das que podem ser escolhidas."""
    opcoes = []
    for disco in discos:
        modelo = (disco.get("model") or "").strip() or "sem modelo"
        tabela = (disco.get("pttype") or "sem tabela").upper()
        no_sistema = os.path.realpath(caminho(disco)) in bloqueados
        marca = "   <- Linux em uso aqui: bloqueado" if no_sistema else ""
        print(f"\n  {caminho(disco)}  {modelo}  {tamanho_legivel(disco.get('size'))}  "
              f"tabela {tabela}{marca}")
        particoes = [p for p in disco.get("children") or [] if p.get("type") == "part"]
        if not particoes:
            print("         (sem partições)")
        for particao in particoes:
            if no_sistema:
                print(f"         {descrever_particao(particao)}")
            else:
                opcoes.append((disco, particao))
                print(f"    [{len(opcoes):>2}] {descrever_particao(particao)}")
    return opcoes


def avisar_fstab(disco):
    """Avisa se o /etc/fstab monta alguma partição desse disco (o UUID pode mudar)."""
    chaves = set()
    for d in descendentes(disco):
        chaves.add(caminho(d))
        if d.get("uuid"):
            chaves.add(d["uuid"])
    try:
        linhas = [l for l in Path("/etc/fstab").read_text().splitlines()
                  if l.strip() and not l.lstrip().startswith("#")]
    except OSError:
        return
    usadas = [l for l in linhas if any(chave in l for chave in chaves)]
    if usadas:
        aviso("o /etc/fstab monta partições desse disco. Depois de formatar, o UUID muda;")
        aviso("atualize ou comente estas linhas:")
        for linha in usadas:
            print(f"         {linha.strip()}")


def escolher_particao(particao_inicial, iso):
    titulo("Partição de destino")
    bloqueados = discos_do_sistema()
    opcoes = listar_particoes(ler_discos(), bloqueados)
    if not opcoes:
        falhar("não há partições disponíveis fora do disco onde o Linux está rodando.")

    escolha = None
    if particao_inicial:
        alvo = os.path.realpath(particao_inicial)
        escolha = next((o for o in opcoes if os.path.realpath(caminho(o[1])) == alvo), None)
        if not escolha:
            aviso(f"{particao_inicial} não está entre as partições que podem ser usadas.")
    while not escolha:
        resposta = perguntar("\nNúmero da partição onde o Windows será instalado")
        if resposta.isdigit() and 1 <= int(resposta) <= len(opcoes):
            escolha = opcoes[int(resposta) - 1]
        else:
            aviso("número inválido.")
    disco, particao = escolha

    if os.path.realpath(caminho(disco)) in disco_do_arquivo(iso):
        falhar("a ISO está guardada nesse mesmo disco. Mova a ISO para outro disco e rode de novo.")
    empilhados = [d for d in descendentes(disco) if d.get("type") in TIPOS_EMPILHADOS]
    if empilhados:
        lista = ", ".join(f"{caminho(d)} ({d['type']})" for d in empilhados)
        falhar(f"há volumes ativos nesse disco: {lista}. Feche-os antes "
               "(ex.: cryptsetup close, vgchange -an) e rode de novo.")
    if (disco.get("pttype") or "").lower() == "dos":
        falhar("esse disco usa tabela MBR. O Windows em UEFI precisa de GPT; converter apaga o\n"
               "disco inteiro (ou use o mbr2gpt dentro de um Windows já instalado nele).")
    tem_esp = any((p.get("parttype") or "").lower() == GUID_ESP
                  or (p.get("parttypename") or "") == "EFI System"
                  for p in disco.get("children") or [])

    numero = numero_da_particao(particao)
    print(f"\n  Partição escolhida : {descrever_particao(particao)}")
    print(f"  No instalador      : Partição {numero} ({tamanho_legivel(particao.get('size'))})")
    print(f"  Disco              : {caminho(disco)}  {(disco.get('model') or '').strip()}  "
          f"{tamanho_legivel(disco.get('size'))}")
    print("\n  A VM recebe o DISCO INTEIRO. No instalador do Windows, instale só na partição")
    print("  acima: as outras ficam como estão, desde que você não mexa nelas.")
    if tem_esp:
        ok("o disco já tem partição EFI; o Windows vai usá-la para dar boot.")
    else:
        aviso("esse disco não tem partição EFI. O instalador vai precisar criar uma (~100 MB)")
        aviso("e a reservada (16 MB): sem espaço livre não alocado no disco, a instalação falha.")
        if not confirmar("Continuar mesmo assim?"):
            falhar("cancelado.")
    avisar_fstab(disco)

    print(f"\n  Tudo o que estiver em {caminho(particao)} será APAGADO e não dá para desfazer.")
    if perguntar(f"Para confirmar, digite o nome da partição ({particao['name']})") != particao["name"]:
        falhar("confirmação não confere. Nada foi alterado.")
    return disco, particao


def desmontar_disco(disco):
    """Desmonta tudo do disco: o Linux não pode usar o disco junto com a VM."""
    perguntou = False
    for _ in range(4):
        disco = recarregar(disco)
        pontos = montagens(disco)
        if not pontos:
            return disco
        if not perguntou:
            print("\n  Montado agora nesse disco:")
            for dispositivo, ponto in pontos:
                print(f"    {dispositivo} em {ponto}")
            if not confirmar("Desmontar para continuar?", padrao_sim=True):
                falhar("cancelado: o disco precisa estar desmontado.")
            perguntou = True
        for dispositivo, _ponto in pontos:
            feito = (shutil.which("udisksctl")
                     and rodar(["udisksctl", "unmount", "-b", dispositivo],
                               verificar=False).returncode == 0)
            if not feito:
                rodar_interativo(["sudo", "umount", dispositivo])
        time.sleep(1)
    falhar("não consegui desmontar o disco. Desmonte manualmente e rode de novo.")


def formatar(disco, particao):
    titulo("Formatação")
    if not shutil.which("mkfs.ntfs"):
        aviso("mkfs.ntfs não instalado: formate a partição no próprio instalador do Windows.")
        return disco
    print(f"  {caminho(particao)} pode ser formatada agora em NTFS (formatação rápida).")
    print("  Se preferir, pule: o instalador do Windows também formata.")
    if not confirmar("Formatar agora?"):
        return disco
    rotulo = re.sub(r"[\"'\\]", "", perguntar("Rótulo da partição", "Windows"))[:32] or "Windows"
    disco = desmontar_disco(disco)
    if rodar_interativo(["sudo", "mkfs.ntfs", "-Q", "-L", rotulo, caminho(particao)]) != 0:
        falhar("a formatação falhou.")
    rodar(["udevadm", "settle"], verificar=False)
    ok(f"{caminho(particao)} formatada em NTFS com o rótulo '{rotulo}'.")
    # O ambiente gráfico (KDE/GNOME) costuma montar sozinho a partição recém-formatada;
    # espera alguns segundos para isso acontecer agora, e não depois com a VM ligada.
    for _ in range(5):
        time.sleep(1)
        disco = recarregar(disco)
        if montagens(disco):
            break
    return disco


# -------------------------------------------------------------- permissões

def usuario_do_qemu():
    try:
        for linha in Path("/etc/libvirt/qemu.conf").read_text().splitlines():
            definido = re.match(r'\s*user\s*=\s*"([^"]+)"', linha)
            if definido:
                return definido.group(1)
    except OSError:
        pass
    for nome in ("libvirt-qemu", "qemu"):
        if rodar(["getent", "passwd", nome], verificar=False).returncode == 0:
            return nome
    return None


def pode_atravessar(pasta, usuario):
    if pasta.stat().st_mode & 0o001:
        return True
    acl = rodar(["getfacl", "--omit-header", "-p", str(pasta)], verificar=False).stdout
    return re.search(rf"^user:{re.escape(usuario)}:..x", acl, re.MULTILINE) is not None


def liberar_acesso_iso(iso):
    titulo("Acesso do libvirt à ISO")
    usuario = usuario_do_qemu()
    if not usuario or usuario in ("root", "+0"):
        ok("o QEMU do libvirt roda como root; nada a liberar.")
        return
    pendentes = [p for p in reversed(iso.parents) if not pode_atravessar(p, usuario)]
    if not pendentes:
        ok(f"o usuário '{usuario}' do libvirt já consegue chegar até a ISO.")
        return
    print(f"  O QEMU do libvirt roda como '{usuario}' e não consegue atravessar estas pastas:")
    for pasta in pendentes:
        print(f"    {pasta}")
    print("  A liberação é só de passagem (x): ele não lista nem lê o conteúdo dessas pastas.")
    if not confirmar("Liberar?", padrao_sim=True):
        falhar("sem essa permissão a VM não lê a ISO. Outra opção: mover a ISO para "
               "/var/lib/libvirt/images.")
    for pasta in pendentes:
        cmd = ["setfacl", "-m", f"u:{usuario}:x", str(pasta)]
        if pasta.stat().st_uid != os.getuid():
            cmd = ["sudo", *cmd]
        if rodar_interativo(cmd) != 0:
            falhar(f"não consegui liberar {pasta}.")
    ok("acesso liberado.")


# ---------------------------------------------------------------------- VM

def caminho_estavel(disco):
    """Caminho em /dev/disk/by-id, que não muda entre boots como o /dev/sdX."""
    alvo = os.path.realpath(caminho(disco))
    candidatos = []
    pasta = Path("/dev/disk/by-id")
    if pasta.is_dir():
        for link in pasta.iterdir():
            if os.path.realpath(link) != alvo:
                continue
            preferido = (link.name.startswith(("ata-", "nvme-", "usb-", "scsi-"))
                         and "eui." not in link.name)
            candidatos.append((0 if preferido else 1, link.name, str(link)))
    return min(candidatos)[2] if candidatos else caminho(disco)


def virsh(*args):
    return rodar(["virsh", "-c", CONEXAO, *args], verificar=False)


def estado_da_vm(nome):
    resultado = virsh("domstate", nome)
    return resultado.stdout.strip() if resultado.returncode == 0 else None


def remover_vm(nome, perguntar_se_ligada=True):
    estado = estado_da_vm(nome)
    if estado is None:
        print(f"Não existe VM chamada '{nome}'.")
        return
    if estado == "running":
        if perguntar_se_ligada and not confirmar(
                f"A VM '{nome}' está ligada. Desligar à força e remover?"):
            falhar("cancelado.")
        virsh("destroy", nome)
    for extras in (["--nvram", "--tpm"], ["--nvram"], []):
        resultado = virsh("undefine", nome, *extras)
        if resultado.returncode == 0:
            ok(f"VM '{nome}' removida. O disco não foi alterado.")
            return
    falhar(f"não consegui remover a VM: {resultado.stderr.strip()}")


def memoria_padrao():
    try:
        total_kib = int(re.search(r"MemTotal:\s+(\d+)",
                                  Path("/proc/meminfo").read_text()).group(1))
    except (OSError, AttributeError, ValueError):
        return 4096
    return max(4096, min(8192, total_kib // 1024 // 2))


def comando_virt_install(nome, iso, disco_estavel, memoria, cpus, perfil):
    return ["virt-install", "--connect", CONEXAO, "--name", nome,
            "--os-variant", perfil,
            "--memory", str(memoria), "--vcpus", str(cpus), "--cpu", "host-passthrough",
            "--boot", "firmware=efi,"
                      "firmware.feature0.name=secure-boot,firmware.feature0.enabled=yes,"
                      "firmware.feature1.name=enrolled-keys,firmware.feature1.enabled=yes",
            "--tpm", "backend.type=emulator,backend.version=2.0,model=tpm-crb",
            "--disk", f"path={iso},device=cdrom,bus=sata,readonly=on,boot.order=1",
            "--disk", f"path={disco_estavel},format=raw,bus=sata,cache=none,boot.order=2",
            "--network", "none", "--import", "--print-xml"]


def criar_vm(nome, iso, disco, memoria, cpus):
    titulo("Criando a VM")
    estado = estado_da_vm(nome)
    if estado == "running":
        falhar(f"a VM '{nome}' está ligada. Desligue-a no virt-manager ou use --remover.")
    if estado is not None:
        print(f"  Já existe uma VM chamada '{nome}' (desligada).")
        if not confirmar("Recriar com a ISO e o disco escolhidos agora? (o disco não é tocado)",
                         padrao_sim=True):
            falhar("cancelado.")
        remover_vm(nome, perguntar_se_ligada=False)

    disco_estavel = caminho_estavel(disco)
    erro = ""
    for perfil in ("win11", "win10"):
        resultado = rodar(comando_virt_install(nome, iso, disco_estavel, memoria, cpus, perfil),
                          verificar=False)
        if resultado.returncode == 0:
            break
        erro = resultado.stderr.strip()
    else:
        if "already in use by other guests" in erro:
            falhar("esse disco já está configurado em outra VM do libvirt:\n"
                   f"  {erro}\n"
                   "Desligue e apague a VM antiga (no virt-manager ou com\n"
                   "  virsh -c qemu:///system undefine NOME --nvram --tpm)\n"
                   "ou rode este script com --nome NOME_DELA para recriá-la.")
        falhar(f"o virt-install não conseguiu montar a VM:\n{erro}")

    with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as arquivo:
        arquivo.write(resultado.stdout)
    try:
        definido = virsh("define", arquivo.name)
    finally:
        os.unlink(arquivo.name)
    if definido.returncode != 0:
        falhar(f"o libvirt recusou a VM: {definido.stderr.strip()}")
    ok(f"VM '{nome}' criada: UEFI + Secure Boot, TPM 2.0, {memoria} MiB, {cpus} vCPUs, sem rede")
    ok(f"disco da VM: {disco_estavel}")


def abrir_console(nome):
    subprocess.Popen(["virt-manager", "--connect", CONEXAO, "--show-domain-console", nome],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def instrucoes_finais(nome, particao):
    numero = numero_da_particao(particao)
    remover = f"python3 {sys.argv[0]} --remover"
    if nome != NOME_VM_PADRAO:
        remover += f" --nome {nome}"
    print(f"""
=== Pronto: console aberto no virt-manager (a VM está desligada) ===

  1. Clique em "Ligar" (▶). Logo em seguida clique dentro da tela e aperte Enter
     várias vezes: é o aviso "Press any key to boot from CD or DVD".
  2. No instalador, instale o Windows na Partição {numero} ({tamanho_legivel(particao.get('size'))}).
     Não mexa nas outras partições.
  3. Quando o instalador reiniciar pela primeira vez, desligue a VM:
     botão Desligar (▾) -> "Forçar desligamento".
  4. No Linux, atualize o GRUB para ele achar o Windows (ex.: sudo update-grub), reinicie
     o PC e entre no Windows para terminar a instalação no hardware de verdade.
  5. Com o Windows funcionando, apague a VM:
     {remover}

  Passo a passo completo, inclusive a limpeza (debloat) do Windows: windows/README.md
""")


# -------------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(
        description="Instala o Windows numa partição de um disco real pelo virt-manager.")
    parser.add_argument("--iso", help="caminho da ISO do Windows (o script confirma antes de usar)")
    parser.add_argument("--particao",
                        help="partição de destino, ex.: /dev/sdb3 (o script confirma antes de usar)")
    parser.add_argument("--sha256", help="SHA-256 publicado pela Microsoft, para conferir a ISO")
    parser.add_argument("--nome", default=NOME_VM_PADRAO,
                        help=f"nome da VM (padrão: {NOME_VM_PADRAO})")
    parser.add_argument("--memoria", type=int, help="memória da VM em MiB (padrão: até 8192)")
    parser.add_argument("--cpus", type=int, help="vCPUs da VM (padrão: até 4)")
    parser.add_argument("--verificar", action="store_true",
                        help="só confere as dependências e lista os discos, sem alterar nada")
    parser.add_argument("--remover", action="store_true",
                        help="apaga a VM criada pelo script (o disco não é tocado)")
    args = parser.parse_args()

    if os.geteuid() == 0:
        aviso("rode como seu usuário normal: o script pede sudo só quando precisa.")

    if args.remover:
        if not shutil.which("virsh"):
            falhar("virsh não encontrado.")
        remover_vm(args.nome)
        return

    verificar_dependencias()
    verificar_modo_do_pc(interativo=not args.verificar)
    if args.verificar:
        titulo("Discos (só leitura)")
        listar_particoes(ler_discos(), discos_do_sistema())
        print("\nNada foi alterado.")
        return

    iso = escolher_iso(args.iso)
    conferir_hash(iso, args.sha256)
    disco, particao = escolher_particao(args.particao, iso)
    disco = formatar(disco, particao)
    disco = desmontar_disco(disco)
    liberar_acesso_iso(iso)
    criar_vm(args.nome, iso, disco, args.memoria or memoria_padrao(),
             args.cpus or min(4, os.cpu_count() or 2))
    abrir_console(args.nome)
    instrucoes_finais(args.nome, particao)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCancelado.")
        sys.exit(130)
