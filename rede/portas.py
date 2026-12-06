#!/usr/bin/env python3
"""Gerir portas abertas e conexões de rede, com veredito opcional de uma LLM local.

Uso:
  portas.py portas   [--sudo] [--llm MODELO]       portas escutando e o processo dono
  portas.py firewall status|bloquear|liberar [PORTA] [--proto tcp|udp]   regras do ufw
  portas.py encerrar PORTA                         encerra o processo que escuta na porta
  portas.py conexoes [--llm MODELO]                conexões do NetworkManager (nmcli)
  portas.py conexao  ligar|desligar|apagar|detalhes NOME
  portas.py perguntar ALVO [PERGUNTA] [--llm MODELO]   checkup de uma porta ou conexão

--llm pede ao Ollama (localhost:11434) um veredito curto para cada linha.
'portas' e 'conexoes' saem como linhas @item, que a janela mostra como lista com botões.
Comandos que mexem no sistema pedem a senha do sudo. Só biblioteca padrão.
"""
import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request

OLLAMA_URL = "http://localhost:11434/api/generate"

PROMPT = """Você é um administrador de sistemas Linux. Abaixo está uma lista de {oque} \
desta máquina (desktop pessoal). Para CADA linha, na mesma ordem, responda numa linha só:
<número>. <o que provavelmente é> — <OK | ATENÇÃO | SUSPEITO>: <motivo em poucas palavras>
Diga se está exposta à rede (0.0.0.0, [::], *) ou só local (127.0.0.1, [::1]). \
Não invente certeza: se não souber, diga "desconhecido". Responda em português.

{tabela}"""


def rodar(cmd, sudo=False):
    if sudo:
        cmd = ["sudo", *cmd]
    r = subprocess.run(cmd, text=True, capture_output=not sudo)
    if r.returncode != 0:
        sys.exit(f"Falhou: {' '.join(cmd)}\n{r.stderr or ''}".rstrip())
    return r.stdout


def perguntar_llm(modelo, oque, linhas):
    tabela = "\n".join(f"{i}. {l}" for i, l in enumerate(linhas, start=1))
    print(f"Pedindo veredito ao {modelo}...")
    body = json.dumps({"model": modelo, "prompt": PROMPT.format(oque=oque, tabela=tabela),
                       "stream": False, "think": False,
                       "options": {"temperature": 0.2}}).encode()
    req = urllib.request.Request(OLLAMA_URL, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            resposta = json.loads(resp.read())["response"]
    except urllib.error.URLError as e:
        sys.exit(f"Ollama falhou ({e}). Ele está rodando e o modelo {modelo} está instalado?")
    # "3. DNS — OK: ..." -> {3: "DNS — OK: ..."}
    return {int(m[1]): m[2].strip() for m in re.finditer(r"^\s*(\d+)\.\s*(.+)$", resposta, re.M)}


def item(texto, *acoes):
    """Linha da lista da janela: acoes = (rótulo, [args]) …"""
    campos = [texto.replace("\t", " ")]
    for rotulo, args in acoes:
        campos += [rotulo, "\x1f".join(args)]
    print("@item\t" + "\t".join(campos))


def ler_portas(sudo):
    """Uma entrada por (protocolo, endereço, porta, processo), sem repetidas."""
    saida = subprocess.run(["sudo", "ss", "-tulpnH"] if sudo else ["ss", "-tulpnH"],
                           text=True, stdout=subprocess.PIPE).stdout
    vistas = {}
    for linha in saida.splitlines():
        partes = linha.split()
        if len(partes) < 5:
            continue
        proto, local = partes[0], partes[4]
        endereco, _, porta = local.rpartition(":")
        procs = sorted(set(re.findall(r'\("([^"]+)",pid=(\d+)', linha)))
        processo = ", ".join(f"{n} ({p})" for n, p in procs) or "?"
        vistas[(proto, endereco, porta, processo)] = None
    return sorted(vistas, key=lambda v: (int(v[2]) if v[2].isdigit() else 0, v[0]))


def cmd_portas(args):
    portas = ler_portas(args.sudo)
    if not portas:
        sys.exit("Nenhuma porta escutando.")
    linhas = [f"{proto:<4} {porta:>5}  {endereco:<22} {processo}"
              for proto, endereco, porta, processo in portas]
    vereditos = perguntar_llm(args.llm, "portas TCP/UDP escutando (protocolo, porta, endereço, processo)",
                              linhas) if args.llm else {}
    llm = [f"--llm={args.llm}"] if args.llm else []
    print(f"{len(portas)} porta(s) escutando.")
    if not args.sudo and any(p[3] == "?" for p in portas):
        print("? = processo de outro usuário (root). Marque --sudo para ver.")
    for i, ((proto, _, porta, _), linha) in enumerate(zip(portas, linhas), start=1):
        veredito = vereditos.get(i)
        item(f"{linha}  →  {veredito}" if veredito else linha,
             ("Encerrar", ["encerrar", porta]),
             ("Bloquear", ["firewall", "bloquear", porta, f"--proto={proto}"]),
             ("Liberar", ["firewall", "liberar", porta, f"--proto={proto}"]),
             ("Perguntar", ["perguntar", porta, *llm]))


def cmd_firewall(args):
    if args.acao == "status":
        print(rodar(["ufw", "status", "verbose"], sudo=True) or "", end="")
        return
    if not args.porta or not args.porta.isdigit():
        sys.exit("Informe a porta (número).")
    alvo = f"{args.porta}/{args.proto}" if args.proto else args.porta
    rodar(["ufw", "deny" if args.acao == "bloquear" else "allow", alvo], sudo=True)
    rodar(["ufw", "status", "numbered"], sudo=True)


def cmd_encerrar(args):
    pids = sorted({p for proto, e, porta, proc in ler_portas(True) if porta == args.porta
                   for p in re.findall(r"\((\d+)\)", proc)})
    if not pids:
        sys.exit(f"Nenhum processo escutando na porta {args.porta}.")
    for pid in pids:
        nome = subprocess.run(["ps", "-o", "comm=", "-p", pid], text=True,
                              stdout=subprocess.PIPE).stdout.strip()
        print(f"Porta {args.porta}: {nome} (PID {pid})")
    if input("Encerrar? Digite sim: ").strip().lower() != "sim":
        sys.exit("Nada feito.")
    rodar(["kill", "-TERM", *pids], sudo=True)
    print("Sinal de encerramento enviado.")


def campos_nmcli(linha):
    """Separa a saída -t do nmcli, onde ':' dentro de um campo vem como '\\:'."""
    return [c.replace("\\:", ":") for c in re.split(r"(?<!\\):", linha)]


def cmd_conexoes(args):
    saida = rodar(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE,ACTIVE,AUTOCONNECT", "con", "show"])
    linhas, conexoes = [], []
    for l in saida.splitlines():
        nome, tipo, disp, ativa, auto = campos_nmcli(l)
        conexoes.append((nome, disp))
        linhas.append(f"{nome:<28} {tipo:<16} {disp or '-':<16} "
                      f"{'ativa' if ativa == 'yes' else 'inativa':<8} auto={auto}")
    vereditos = perguntar_llm(args.llm, "conexões de rede do NetworkManager (nome, tipo, dispositivo, estado)",
                              linhas) if args.llm else {}
    llm = [f"--llm={args.llm}"] if args.llm else []
    print(f"{len(linhas)} conexão(ões).")
    for i, ((nome, disp), linha) in enumerate(zip(conexoes, linhas), start=1):
        veredito = vereditos.get(i)
        item(f"{linha}  →  {veredito}" if veredito else linha,
             ("Ligar", ["conexao", "ligar", nome]),
             ("Desligar", ["conexao", "desligar", nome]),
             ("Perguntar", ["perguntar", disp or nome, *llm]))


def tentar(cmd):
    """Saída de um comando de checkup; erro vira texto, não interrompe."""
    try:
        r = subprocess.run(cmd, text=True, capture_output=True, timeout=20)
        return (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"({e})"


def checkup_porta(porta):
    partes = []
    linhas = [" ".join(map(str, p)) for p in ler_portas(False) if p[2] == porta]
    partes.append(("Portas escutando (proto endereço porta processo)", "\n".join(linhas) or "nenhuma"))
    for pid in sorted({p for l in linhas for p in re.findall(r"\((\d+)\)", l)}):
        partes.append((f"Processo {pid}", tentar(["ps", "-o", "user=,lstart=,unit=,args=", "-p", pid])))
        exe = tentar(["readlink", f"/proc/{pid}/exe"])
        partes.append((f"Executável {pid}", exe))
        if exe.startswith("/"):
            partes.append((f"Pacote dono de {exe}", tentar(["dpkg", "-S", exe])))
        partes.append((f"cgroup {pid} (mostra docker, snap, serviço)", tentar(["cat", f"/proc/{pid}/cgroup"])))
    if any("?" in l for l in linhas):
        partes.append(("Observação", "processo de root sem nome; rode 'portas --sudo' para ver"))
    partes.append(("Regras do firewall", tentar(["sudo", "-n", "ufw", "status"])))
    return partes


def docker_da_ponte(ponte):
    """Rede docker e contêineres ligados a uma ponte (br-xxxx ou docker0)."""
    for rede in tentar(["docker", "network", "ls", "-q", "--no-trunc"]).split():
        info = json.loads(tentar(["docker", "network", "inspect", rede]) or "[{}]")[0]
        nome_ponte = info.get("Options", {}).get("com.docker.network.bridge.name") \
            or f"br-{rede[:12]}"
        if nome_ponte == ponte:
            conteineres = [c["Name"] for c in info.get("Containers", {}).values()]
            return info.get("Name"), conteineres
    return None, []


def checkup_conexao(alvo):
    partes = []
    disp = tentar(["nmcli", "-g", "GENERAL.DEVICES", "con", "show", "id", alvo]).splitlines()
    disp = disp[0] if disp and not disp[0].startswith("Erro") and disp[0] else alvo
    partes.append(("nmcli", tentar(["nmcli", "-f", "connection.id,connection.type,connection.interface-name,"
                                    "connection.autoconnect,ipv4.method,ipv4.addresses,GENERAL.STATE",
                                    "con", "show", "id", alvo])))
    link = tentar(["ip", "-d", "-o", "link", "show", "dev", disp])
    partes.append((f"ip link {disp}", link))
    partes.append((f"Endereços {disp}", tentar(["ip", "-brief", "addr", "show", "dev", disp])))
    partes.append((f"Rotas por {disp}", tentar(["ip", "route", "show", "dev", disp]) or "nenhuma"))
    ponte = re.search(r" master (\S+)", link)
    ponte = ponte.group(1) if ponte else (disp if " bridge " in link else None)
    if ponte:
        rede, conteineres = docker_da_ponte(ponte)
        if rede:
            partes.append((f"Rede docker da ponte {ponte}", f"{rede}; contêineres: {', '.join(conteineres) or 'nenhum'}"))
            if disp.startswith("veth"):
                indice = tentar(["cat", f"/sys/class/net/{disp}/ifindex"])
                for c in conteineres:
                    if tentar(["docker", "exec", c, "cat", "/sys/class/net/eth0/iflink"]) == indice:
                        partes.append(("Contêiner deste veth", c))
        elif ponte.startswith("virbr"):
            partes.append(("libvirt", tentar(["virsh", "net-list", "--all"])))
    if disp.startswith("tailscale"):
        partes.append(("tailscaled", tentar(["systemctl", "is-active", "tailscaled"])))
    return partes


def cmd_perguntar(args):
    pergunta = args.pergunta or "De onde vem isso, o que faz e é seguro?"
    partes = checkup_porta(args.alvo) if args.alvo.isdigit() else checkup_conexao(args.alvo)
    texto = "\n\n".join(f"## {t}\n{c}" for t, c in partes)
    print(f"Checkup de {args.alvo}:\n\n{texto}")
    if not args.llm:
        print("\nSem modelo: só o checkup.")
        return
    print(f"\nPerguntando ao {args.llm}...")
    prompt = (f"Você é um administrador de sistemas Linux num desktop pessoal. Com base SÓ no checkup "
              f"abaixo sobre '{args.alvo}', responda em português, curto e direto:\n{pergunta}\n"
              f"Termine com uma linha 'Veredito: OK | ATENÇÃO | SUSPEITO — motivo'. "
              f"Se o checkup não basta, diga o que falta verificar.\n\n{texto}")
    body = json.dumps({"model": args.llm, "prompt": prompt, "stream": False, "think": False,
                       "options": {"temperature": 0.2}}).encode()
    req = urllib.request.Request(OLLAMA_URL, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            print("\n" + json.loads(resp.read())["response"].strip())
    except urllib.error.URLError as e:
        sys.exit(f"Ollama falhou ({e}). Ele está rodando e o modelo {args.llm} está instalado?")


def cmd_conexao(args):
    if args.acao == "detalhes":
        print(rodar(["nmcli", "con", "show", "id", args.nome]), end="")
        return
    if args.acao == "apagar" and input(f"Apagar a conexão '{args.nome}'? Digite sim: ") \
            .strip().lower() != "sim":
        sys.exit("Nada feito.")
    verbo = {"ligar": "up", "desligar": "down", "apagar": "delete"}[args.acao]
    subprocess.run(["nmcli", "con", verbo, "id", args.nome], check=False)


def main():
    p = argparse.ArgumentParser(description="Gerir portas e conexões de rede")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("portas", help="portas escutando")
    s.add_argument("--sudo", action="store_true", help="ver processos de root (pede senha)")
    s.add_argument("--llm", help="modelo Ollama para o veredito (ex.: gemma4:12b)")
    s = sub.add_parser("firewall", help="regras do ufw")
    s.add_argument("acao", choices=["status", "bloquear", "liberar"])
    s.add_argument("porta", nargs="?")
    s.add_argument("--proto", choices=["tcp", "udp"])
    s = sub.add_parser("encerrar", help="encerra o processo que escuta na porta")
    s.add_argument("porta")
    s = sub.add_parser("conexoes", help="conexões do NetworkManager")
    s.add_argument("--llm", help="modelo Ollama para o veredito (ex.: gemma4:12b)")
    s = sub.add_parser("conexao", help="ligar, desligar, apagar ou ver uma conexão")
    s.add_argument("acao", choices=["ligar", "desligar", "apagar", "detalhes"])
    s.add_argument("nome")
    s = sub.add_parser("perguntar", help="checkup de uma porta ou conexão, com pergunta à LLM")
    s.add_argument("alvo", help="número da porta ou nome da conexão/dispositivo")
    s.add_argument("pergunta", nargs="?")
    s.add_argument("--llm", help="modelo Ollama (ex.: gemma4:12b)")
    args = p.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    {"portas": cmd_portas, "firewall": cmd_firewall, "encerrar": cmd_encerrar,
     "conexoes": cmd_conexoes, "conexao": cmd_conexao,
     "perguntar": cmd_perguntar}[args.cmd](args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nInterrompido.")
