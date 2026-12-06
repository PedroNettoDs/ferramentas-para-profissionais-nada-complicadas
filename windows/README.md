# Instalar o Windows numa partição real pelo virt-manager

Instala o Windows 10 ou 11 numa partição de um disco do PC **sem pendrive e
sem sair do Linux**: o instalador roda numa máquina virtual que recebe o disco
físico inteiro e grava direto nele. Na primeira reinicialização você desliga a
VM, reinicia o PC e termina a instalação no hardware de verdade.

O script `instalar_windows_vm.py` cuida da parte arriscada: confere as
dependências, pergunta e confirma a ISO e a partição, bloqueia o disco onde o
Linux está rodando, formata a partição (opcional), desmonta o que for preciso e
abre a VM pronta no virt-manager (UEFI + Secure Boot + TPM 2.0 emulados, sem
rede).

```
Linux (virt-manager) ──> VM com o instalador ──> grava na partição real
                                                        │
               PC reinicia no Windows <─────────────────┘
          (termina a instalação no hardware de verdade)
```

## Antes de começar

- **Faça backup.** A partição escolhida é apagada.
- O PC precisa iniciar em **UEFI** e o disco de destino precisa ter tabela
  **GPT**. O script confere as duas coisas.
- O disco onde o Linux está rodando **nunca** pode ser usado (a VM recebe o disco
  inteiro). O script bloqueia esse disco automaticamente.
- Se o disco de destino não tiver partição EFI, deixe uns 200 MB de espaço não
  alocado nele para o instalador criar a partição EFI e a reservada.
- Para o **Windows 11**, o PC de verdade também precisa de TPM 2.0 e Secure Boot
  (a VM só emula isso durante a instalação).

## 1. Instalar o virt-manager

O script verifica tudo sozinho e, se faltar algo, mostra os comandos para a sua
distro e para. Para adiantar:

| Distro | Comando |
| --- | --- |
| Ubuntu / Debian / Mint | `sudo apt install virt-manager virtinst qemu-system-x86 libvirt-daemon-system ovmf swtpm swtpm-tools acl ntfs-3g` |
| Fedora | `sudo dnf install virt-manager virt-install libvirt qemu-kvm edk2-ovmf swtpm swtpm-tools acl ntfsprogs` |
| Arch / Manjaro | `sudo pacman -S --needed virt-manager virt-install libvirt qemu-desktop edk2-ovmf swtpm dnsmasq acl ntfs-3g` |
| openSUSE | `sudo zypper install virt-manager virt-install libvirt qemu-x86 qemu-ovmf-x86_64 swtpm acl ntfs-3g` |

Depois, em qualquer distro:

```bash
sudo systemctl enable --now libvirtd
sudo usermod -aG libvirt $USER   # depois saia e entre de novo na sessão
```

Se o `/dev/kvm` não existir, ative a virtualização na BIOS/UEFI do PC (AMD-V/SVM
nos AMD, Intel VT-x nos Intel).

Para conferir sem alterar nada:

```bash
python3 windows/instalar_windows_vm.py --verificar
```

## 2. Baixar a ISO oficial

1. Acesse <https://www.microsoft.com/pt-br/software-download/windows11> (ou a
   página do Windows 10).
2. Em **Baixar imagem de disco (ISO)**, escolha a edição de várias edições x64,
   clique em **Baixar agora**, escolha o idioma e confirme.
3. Clique em **64-bit Download**. O link vale por 24 horas.
4. Na mesma página, em **Verifique seu download**, copie o **SHA-256** do seu
   idioma. O script usa esse valor para confirmar que a ISO é oficial e chegou
   inteira.

Guarde a ISO em **outro disco**, não no disco onde o Windows vai ser instalado.

## 3. Rodar o script

```bash
python3 windows/instalar_windows_vm.py
```

Rode como seu usuário normal; o script pede `sudo` só para formatar (e, se
precisar, para desmontar). Ele faz, nesta ordem:

1. **Confere as dependências** (virt-manager, libvirt, KVM, OVMF com Secure Boot,
   swtpm). Se faltar algo, mostra o guia de instalação e para.
2. **Pergunta a ISO**, mostra tamanho e rótulo e pede confirmação. Arrastar o
   arquivo para o terminal funciona.
3. **Confere o SHA-256** que você colar (Enter pula).
4. **Lista discos e partições**, com o disco do Linux marcado como bloqueado.
   Você escolhe a partição pelo número, o script mostra o resumo e pede que você
   **digite o nome da partição** (ex.: `sdb3`) para confirmar.
5. **Oferece formatar** a partição em NTFS (formatação rápida). Pode pular: o
   instalador do Windows também formata.
6. **Desmonta** tudo do disco de destino (o ambiente gráfico costuma montar a
   partição nova sozinho).
7. **Libera a passagem** do usuário do libvirt pelas pastas até a ISO (só
   permissão `x`, sem listar nem ler o conteúdo delas).
8. **Cria a VM** e **abre o console no virt-manager**, ainda desligada.

Opções para pular perguntas (o script continua confirmando antes de usar):

| Opção | Para quê |
| --- | --- |
| `--iso CAMINHO` | ISO do Windows |
| `--particao /dev/sdXN` | partição de destino |
| `--sha256 HASH` | SHA-256 publicado pela Microsoft |
| `--nome NOME` | nome da VM (padrão: `instalador-windows`) |
| `--memoria MiB` / `--cpus N` | recursos da VM (padrão: até 8192 MiB e 4 vCPUs) |
| `--verificar` | só confere dependências e lista os discos |
| `--remover` | apaga a VM (o disco não é tocado) |

## 4. No instalador do Windows

1. No virt-manager, clique em **Ligar** (▶). Logo em seguida clique dentro da
   tela e aperte **Enter várias vezes**: o aviso *Press any key to boot from CD
   or DVD* dura poucos segundos.
2. Escolha idioma e teclado. Se pedir chave, use a sua ou **Não tenho uma chave
   do produto** e escolha a mesma edição da sua licença (ex.: Pro); a ativação
   acontece no PC de verdade.
3. Na tela de discos, selecione a partição com o **número e o tamanho que o
   script mostrou** (ex.: *Disco 0 Partição 3*) e avance. **Não mexa nas outras
   partições.**
4. Espere copiar os arquivos. **Na primeira reinicialização, desligue a VM:**
   botão Desligar (▾) → **Forçar desligamento**.

> Por que desligar nesse ponto? A configuração de hardware e a criptografia do
> dispositivo do Windows acontecem depois. Fazendo isso no PC de verdade, o
> Windows detecta os drivers reais e não fica preso ao TPM emulado da VM (o que
> poderia pedir a chave de recuperação do BitLocker depois).

## 5. Terminar no PC de verdade

1. No Linux, faça o GRUB achar o Windows (com `GRUB_DISABLE_OS_PROBER=false` em
   `/etc/default/grub`):
   - Ubuntu / Debian: `sudo update-grub`
   - Fedora: `sudo grub2-mkconfig -o /boot/grub2/grub.cfg`
   - Arch: `sudo grub-mkconfig -o /boot/grub/grub.cfg`

   Procure na saída algo como `Found Windows Boot Manager on /dev/sdb1`.
   Outra opção é escolher o disco no menu de boot da placa-mãe (F8, F11 ou F12).
2. Reinicie e entre em **Windows Boot Manager**. A instalação continua sozinha
   ("Preparando dispositivos") e depois vem a configuração inicial, que pede
   internet.
3. Com o Windows funcionando, volte ao Linux e apague a VM, para ninguém dar
   boot nesse mesmo Windows por ela:

   ```bash
   python3 windows/instalar_windows_vm.py --remover
   ```

## 6. Deixar o Windows leve (debloat)

Em vez de ISOs "lite" de terceiros (impossíveis de auditar e que às vezes
quebram atualizações), o caminho mais seguro é instalar a ISO oficial e limpar
depois.

1. **Atualize o Windows** primeiro (Configurações → Windows Update) e reinicie.
2. **Crie um ponto de restauração.** No PowerShell como administrador:

   ```powershell
   Enable-ComputerRestore -Drive "C:\"
   Checkpoint-Computer -Description "Antes do debloat" -RestorePointType "MODIFY_SETTINGS"
   ```

3. **Rode o [Win11Debloat](https://github.com/Raphire/Win11Debloat)**, no mesmo
   PowerShell como administrador:

   ```powershell
   & ([scriptblock]::Create((irm "https://debloat.raphi.re/")))
   ```

   O modo **padrão** aplica a seleção recomendada (remove apps pré-instalados,
   desativa telemetria, dicas e anúncios, entre outros). O modo
   **personalizado** deixa escolher item por item. Funciona também no
   Windows 10.
4. Reinicie e confira que o **Windows Update** e a **Segurança do Windows**
   continuam funcionando.

Se algo der errado, volte pelo ponto de restauração: Painel de Controle →
Recuperação → Abrir a Restauração do Sistema.

## 7. Dual boot com o Linux

- **Inicialização Rápida:** desative no Windows (`powercfg /h off` no prompt
  como administrador). Com ela ligada, o Linux não consegue montar a partição do
  Windows para escrita.
- **fstab:** se o Linux monta a partição do Windows, o UUID muda depois da
  formatação. Veja o novo com `lsblk -f` e atualize a linha no `/etc/fstab`.
- **Entradas antigas de boot:** se você substituiu outro Windows cujo boot ficava
  em outro disco, apague a pasta `EFI/Microsoft` antiga dessa partição EFI e a
  entrada correspondente (`sudo efibootmgr` lista; `sudo efibootmgr -b XXXX -B`
  apaga) e rode o comando do GRUB de novo.
- **Relógio:** o Windows usa a hora local e o Linux usa UTC, então um dos dois
  fica com a hora errada. Para o Linux seguir o Windows:
  `timedatectl set-local-rtc 1`.

## Problemas comuns

| Sintoma | Causa e solução |
| --- | --- |
| Tela UEFI com `failed to start Boot0002 "UEFI QEMU DVD-ROM": Time out` | Ninguém apertou tecla no *Press any key*. Forçar desligamento → Ligar → Enter várias vezes. |
| `Permission denied` ao ligar a VM, citando a ISO | A liberação de pastas foi recusada. Rode o script de novo ou mova a ISO para `/var/lib/libvirt/images`. |
| "Este PC não pode executar o Windows 11" | A VM não está com TPM/Secure Boot. Recrie pelo script (ele configura os dois). |
| O instalador não deixa usar a partição | Disco MBR ou sem espaço para a partição EFI. Veja "Antes de começar". |
| O Windows não aparece no GRUB | os-prober desativado: `GRUB_DISABLE_OS_PROBER=false` em `/etc/default/grub` e rode o comando do GRUB. |
| Tela pedindo a chave de recuperação do BitLocker | A instalação foi concluída dentro da VM. A chave fica na conta Microsoft (aka.ms/myrecoverykey); da próxima vez, desligue a VM na primeira reinicialização. |

## Guardar a ISO

A ISO do Windows quase não comprime: o `install.wim` dentro dela já vem
comprimido. Na ISO do Windows 11 em português, o `zstd -19` foi de 8,1 GiB para
7,9 GiB (só 3 % menor, em uns 16 minutos). Se quiser guardar mesmo assim, junto
com o hash para conferir depois:

```bash
sha256sum Win11.iso > Win11.iso.sha256
zstd -19 -T0 Win11.iso -o Win11.iso.zst     # comprimir
zstd -d Win11.iso.zst && sha256sum -c Win11.iso.sha256   # restaurar e conferir
```

Não suba a ISO para o GitHub: a licença da Microsoft não permite redistribuir e
o GitHub recusa arquivos acima de 100 MB.

Requer: Linux com Python 3.10+, virt-manager, virt-install, libvirt, QEMU/KVM,
OVMF (edk2) com Secure Boot, swtpm, acl; ntfs-3g para formatar.
