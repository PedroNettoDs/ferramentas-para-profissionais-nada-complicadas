# Ferramentas para profissionais nada complicadas

Coleção de scripts em Python para automatizar a produção de vídeo e algumas
tarefas do dia a dia, rodando **100% na máquina local**: transcrição, plano de
cortes, descrição e thumbnail com IA local (Whisper, Ollama, SD-Turbo), além de
conversores e utilitários.

Cada script é independente e sem instalação: roda com `python3 script.py`,
cria o próprio ambiente virtual temporário quando precisa de bibliotecas e o
apaga ao terminar. Nada fica instalado no sistema além de `python3`, `ffmpeg`
e o que cada ferramenta pede explicitamente.

## Estrutura

```
convert/                    Vídeo → GIF, com interface gráfica e por linha de comando
musica/                     Músicas novas a partir de uma referência (ACE-Step 1.5 local)
download/                   Download de vídeos pelo título (yt-dlp) e do código-fonte de sites
transcricao/                Transcrição local de áudio e vídeo (faster-whisper, Whisper)
youtube/                    Pipeline de pós-produção com IA local: cortes, descrição e thumbnail
receptor_saude_kdeconnect/  Recebe e organiza dados de saúde do celular via KDE Connect
windows/                    Instala o Windows numa partição real por uma VM do virt-manager
rede/                       Portas abertas, firewall (ufw) e conexões do nmcli, com veredito da LLM local; o Tor comum das ferramentas
seguranca/                  Como implantar um produto sem falha de segurança: CVEs, notícias, guias e relatório da LLM local
```

## Ferramentas

### `convert/mp4_to_gif.py` — vídeo para GIF com interface gráfica

![Interface do mp4_to_gif](docs/mp4_to_gif.png)

Interface em PyQt6 sobre o ffmpeg para transformar vídeo em GIF com controle
fino de qualidade e tamanho.

- Pré-visualização do quadro na posição escolhida, **já com a largura, as cores
  e o dithering aplicados** (mesma paleta que o GIF final vai usar).
- Qualidade: largura (original ou presets), FPS, quantidade de cores (2 a 256)
  e dithering (Sierra 2-4A, Floyd-Steinberg, Bayer ou nenhum).
- Trecho (início/fim) e loop.
- **Estimativa do tamanho final** recalculada a cada ajuste: converte três
  amostras de 1 s do trecho, lê no GIF o tamanho do primeiro quadro (cheio) e
  dos seguintes (só a diferença) e extrapola para o total de quadros. Erro
  medido entre −1 % e +8 % em relação ao arquivo real.
- Conversão com barra de progresso real e cancelamento.

```bash
python3 convert/mp4_to_gif.py            # abre a janela
python3 convert/mp4_to_gif.py video.mp4  # já abre com o vídeo carregado
```

Requer: `ffmpeg` e PyQt6 (`sudo apt install ffmpeg python3-pyqt6`).

### `convert/video_para_gif.py` — vídeo para GIF por linha de comando

Mesma conversão com paleta otimizada, sem interface, para usar em scripts.

```bash
python3 convert/video_para_gif.py VIDEO
python3 convert/video_para_gif.py VIDEO -o saida.gif --fps 12 --largura 640
python3 convert/video_para_gif.py VIDEO --inicio 5 --duracao 10 --sem-loop
```

Requer: `ffmpeg`.

### `download/baixar_vid.py` — download de vídeos pelo título

Baixa vídeos com yt-dlp salvando cada um com o título como nome de arquivo.
Feito para o Pornhub, que exige impersonação de navegador (`curl_cffi`);
aceita cookies do navegador, limite de resolução e, opcionalmente, roteia
tudo pela rede Tor ([`rede/tor.py`](#redetorpy--o-tor-comum-das-ferramentas)):
o nome do site é resolvido na saída do Tor e a rota de cada circuito aparece na
tela. Pelo Tor, o download que só o ffmpeg ou o rtmpdump fariam (live, RTMP) é
recusado: eles não usam o SOCKS e sairiam direto, do seu IP.

```bash
python3 download/baixar_vid.py URL [URL ...]
python3 download/baixar_vid.py -o pasta_destino -q 720 URL
python3 download/baixar_vid.py -f lista.txt   # uma URL por linha
```

Requer: `ffmpeg`; `tor` só se escolher usar a rede Tor.

### `download/baixar_site.py` — código-fonte de um site

Salva o HTML de cada página de um site e os arquivos que as páginas usam (CSS,
JavaScript, imagens, ícones). Antes, segue os redirecionamentos do endereço,
inclusive os feitos pela própria página (meta refresh, `location.replace`), como
os de encurtadores (`t.co`, `bit.ly`): baixa o site do fim da cadeia. Depois soma
as páginas do `sitemap.xml` e segue os links internos até não achar página nova
ou chegar ao `--limite`. O `robots.txt` só vale com `--respeitar-robots`.
Certificado inválido não para o download: avisa e segue sem verificar.
Site que barra o pedido comum (403, 406, 429, 503; muitos CDNs barram quem diz ser
navegador mas não tem a impressão digital TLS de um) passa a ser pedido como um
Chrome de verdade, pelo `curl_cffi`, o motor de download do
[Scrapling](https://github.com/D4Vinci/Scrapling). Ele é instalado num ambiente
temporário só quando um site barra, e some no fim.
Com `--navegador` (ou quando o site barra até o `curl_cffi`, como no desafio do
Cloudflare), cada página abre num Chromium de verdade pelo Scrapling: o
JavaScript roda, o HTML salvo é o já montado e o desafio do Cloudflare é
resolvido. O Scrapling vai para o ambiente temporário; o Chromium (uns 700 MB)
fica em `~/.cache/ms-playwright`, baixado só na primeira vez (para tirar:
`rm -rf ~/.cache/ms-playwright`). Pelo Tor, o Chromium também passa por ele e o
WebRTC fica bloqueado, para não vazar o seu IP.
Ctrl+C (ou Cancelar na janela) durante o download para e fica com o que veio.
Com `--tor`, todo pedido ao site (e a resolução do nome dele) passa pela rede Tor
e a rota de cada circuito aparece na tela, salto a salto: o site vê o IP de saída
do Tor, não o seu. Muitos sites bloqueiam ou pedem captcha a quem vem do Tor.

```bash
python3 download/baixar_site.py https://www.exemplo.com/
python3 download/baixar_site.py -o pasta_destino --limite 50 https://www.exemplo.com/
python3 download/baixar_site.py --profunda -o ~/Casos/caso1 https://t.co/abc123
python3 download/baixar_site.py --explorar -o ~/Backup/blog https://meublog.blogspot.com/
```

**Explorar** (`--explorar`, ou a marca na janela `baixar`): para site que só mostra
tudo rolando ou clicando. Liga o Chromium sozinho, como o `--navegador`. Em cada
página, rola até três medidas seguidas não trazerem nada novo e clica em
"próxima" e "carregar mais". Só clica em controle sem endereço próprio (botão ou
link sem `href`, com `#` ou `javascript:`), visível, fora de formulário e sem
palavra proibida (sair, excluir, comprar, enviar, entrar e outras). Link com
endereço não é clicado: entra na fila de páginas. Quando um clique troca o
conteúdo em vez de somar, cada estado vira `paginas/<nome>__parte-N.html`.
Link e imagem que a página mostrou e depois tirou (lista que recicla os itens da
tela) também entram na fila.
Tetos por página: 300 rolagens seguidas (a conta volta a zero a cada clique que
traz conteúdo), 200 cliques e 15 minutos; ao bater num, avisa e fica com o que
veio. Relógio e contagem regressiva na página não contam como conteúdo novo.
Rolagem dentro de uma caixa com barra própria não é coberta:
só a janela rola.
Na dúvida (nenhuma regra casa, ou mais de uma), a lista de controles vai para a
IA local: só o Ollama desta máquina (`localhost:11434`, modelo do `--llm`, padrão
`gemma4:12b`), nunca pelo Tor. Ela só aponta um controle da lista já filtrada, ou
"nenhum". Sem Ollama ou sem o modelo, avisa o que fazer e segue só com as regras.
Modelo de nuvem do Ollama (nome terminado em `cloud`) é recusado: a lista sairia
da máquina.
No fim, o modelo é descarregado da memória, a não ser que já estivesse lá antes
(outro programa seu o usa).
Privacidade (vale com e sem `--explorar`): só pede endereço público. O que uma
página ou um redirecionamento manda para `localhost`, IP local ou de rede interna
é recusado e anotado. Exceção: o endereço digitado, se já é local (cópia de um
site desta máquina), aceito só naquele host e porta, com aviso. Com `--tor`, o
Chromium também passa pelo Tor e não resolve nome nesta máquina. Quando sobe, o
Chromium faz por conta própria 4 pedidos ao Google (hora, contas, componentes e
pesquisa): não citam o site baixado e, com `--tor`, vão pelo Tor.
Diagramas do mecanismo: [download/docs/explorar.md](download/docs/explorar.md).
Requer o mesmo do `--navegador` (`python3-venv`, Chromium de uns 700 MB na
primeira vez); o Ollama com o modelo é opcional.

**Antes de confiar no backup:**
- A cópia traz o que o site entrega ao navegador (HTML, CSS, JavaScript,
  imagens). Não traz o código que roda no servidor nem o banco de dados.
- O HTML salvo do blogspot não é reimportado pelo Blogger. O backup em XML do
  próprio Blogger é. Vale ter os dois.

**Busca profunda** (`--profunda`, ou a marca na janela `baixar`): além de baixar,
investiga o endereço e escreve um relatório por coleta em `<destino>/<link>/`
(ex.: `caso1/t.co_abc123/`). O `CHECKLIST.md` marca cada coleta como feita ou
falha: redirecionamentos (cada salto, IP, cookies, parâmetros do link), DNS,
domínio (dono, registrador, datas, por RDAP ou WHOIS), hospedagem (rede, ASN,
provedor, país, se há CDN na frente), certificado TLS, download, tráfego (todos
os pedidos e respostas: hosts, status, servidores, cookies, cabeçalhos de
segurança e, no Chromium, tudo o que a página carregou sozinha, com os hosts de
fora e os envios; bruto em `dados/trafego.jsonl`) e conteúdo (formulários que pedem
senha ou cartão, contatos, CNPJ, PIX, redes sociais, IDs de rastreamento,
domínios de fora, JavaScript ofuscado ou que manda dados para Telegram/Discord).
No fim, a LLM local (`--llm`, padrão `gemma4:12b`, pelo Ollama) lê tudo e escreve
o `RELATORIO_LLM.md` com sinais de alerta, de legitimidade e um veredito; o texto
mandado a ela fica em `dados/prompt_llm.txt`, para colar em outra LLM se quiser.
Consulta rdap.org, WHOIS, whois.cymru.com, ip-api.com e o DNS. Com `--tor`, tudo
isso também passa pelo Tor e o DNS vira DNS sobre HTTPS (Cloudflare) pelo Tor; o
serviço que recusar a saída do Tor fica anotado como falha, sem tentar direto.
Sem `--tor`, eles e o site investigado veem o seu IP, e o DNS vai pelo seu
resolvedor. Requer `openssl` e, sem `--tor`, `dig`; `tor` só com `--tor`;
`python3-venv` só quando um site barra.

Na pasta de destino (padrão: `./<domínio>/`) ficam `paginas/` (o HTML byte a
byte como o servidor mandou), `arquivos/` (o resto, separado por domínio) e
`indice.tsv` (qual arquivo veio de qual endereço). O HTML é o que o servidor
entrega, antes de o JavaScript rodar (com `--navegador` ou `--explorar`, o já
montado): sem ele, conteúdo montado só no navegador não aparece. Rodar de novo
baixa tudo outra vez e sobrescreve.

Só biblioteca padrão.

### `analise/procurar_escondido.py` — conteúdo escondido num site salvo

Lê a pasta que o `baixar_site.py` cria (ou qualquer pasta com HTML, scripts e
imagens) e lista o que não aparece para quem só olha a página: comentários do
HTML, texto em elementos escondidos, campos ocultos, `alt` e `title`, trechos
codificados (base64, hexadecimal, binário, `%XX`, `\xXX`) que viram texto,
caracteres invisíveis, o que os scripts da página mandam para o console ou
decodificam, links para fora, endereços do próprio site citados e não salvos,
arquivos cujo conteúdo não bate com a extensão e dados ou texto guardados
dentro de imagens. Mostra também o texto visível de cada página, para comparar.

```bash
python3 analise/procurar_escondido.py PASTA
```

Não executa nada e não acessa a internet. Grava o relatório em
`PASTA/escondidos.md`; o mesmo achado em vários arquivos vira uma linha só.
"Nada encontrado" quer dizer só que estas buscas não acharam: esteganografia
nos pixels, por exemplo, não é vista. Dos metadados de foto (EXIF, XMP) diz
apenas se existem, sem ler.

Só biblioteca padrão.

### `analise/analisar_imagem.py` — transcrição e descrição de uma imagem

Transcreve o texto de uma imagem e descreve o que ela mostra, sem enviar nada
para a internet. O modelo de visão (`gemma4:12b`, no Ollama) olha a imagem e
decide o caminho: documento ou print de tela vai para o tesseract (OCR), que
copia letra por letra; foto vai para o próprio modelo de visão, que transcreve
o que estiver escrito (cartaz, placa, roupa) e descreve a cena e as pessoas. No
fim o modelo confere a extração contra a imagem e diz se o caminho escolhido
foi o certo e se o texto está fiel.

```bash
python3 analise/analisar_imagem.py IMAGEM
python3 analise/analisar_imagem.py IMAGEM --contexto "o que diz o cartaz?"
python3 analise/analisar_imagem.py IMAGEM --json resultado.json
```

No terminal, abre a imagem no visualizador, mostra a transcrição e a descrição
e pergunta "O contexto extraído está correto?". A resposta (e, se não, onde
está o erro) fica em `analise/exemplos_imagem/exemplos.jsonl`, junto com o
veredito do modelo: são os exemplos conferidos por gente, para treinar depois
quem escolhe o caminho. Chamado por outro programa, não pergunta e não grava.

O modelo de visão pode errar ou inventar texto, mais ainda em letra miúda. Ele
descreve a pessoa, não diz quem ela é. Aceita JPEG, PNG e WebP.

Só biblioteca padrão. Requer: Ollama rodando local com o `gemma4:12b`
(`ollama pull gemma4:12b`) e o tesseract com português
(`sudo apt install tesseract-ocr tesseract-ocr-por`). Sem o português, o
documento também vai para o modelo de visão. Com o `ffmpeg` instalado, o print
de tela é ampliado 2x antes do OCR, que assim lê melhor a letra miúda.

### `analise/ler_arquivo.py` — o texto de qualquer arquivo

Lê qualquer arquivo e mostra o texto dele, sem enviar nada para a internet. O
tipo sai do conteúdo (assinatura do arquivo, nomes dentro do zip, comando
`file`), não da extensão. Para cada tipo há uma ordem de ferramentas: a de
Rust primeiro (`pdf-oxide` para PDF, `anytomd` para DOCX, PPTX, XLSX, XLS e
HTML), depois a reserva (`pdftotext`, leitura do zip no próprio script,
`libreoffice`). Ferramenta que falta, falha ou volta sem texto passa a vez
para a próxima.

```bash
python3 analise/ler_arquivo.py ARQUIVO
python3 analise/ler_arquivo.py ARQUIVO --inicio 6001
python3 analise/ler_arquivo.py ARQUIVO --json resultado.json
python3 analise/ler_arquivo.py --ferramentas
```

Lê texto e código, PDF, DOCX, PPTX, XLSX, XLS, DOC, PPT, RTF, ODT, ODS, ODP,
EPUB e HTML. Imagem vai para o `analisar_imagem.py`; a que não é JPEG, PNG ou
WebP vira PNG antes, com o `ffmpeg`. De áudio e vídeo sai só a ficha (duração
e faixas) e de compactado, a lista do que há dentro. Para o que sobrar, sai o
que o comando `file` diz e os trechos legíveis.

O texto sai em páginas de 6000 caracteres (`--tamanho`); o fim de cada página
diz o `--inicio` da seguinte. O `--json` grava o resultado num arquivo, para
outro programa ler: `arquivo`, `tipo`, `bytes`, `tamanho`, `ferramenta`,
`linguagem`, `total`, `inicio`, `fim`, `texto`, `aviso` e `tentativas`. O
Alfred lê esse JSON (`services/_shared/lib_arquivo.py`): mudou um campo aqui,
mude lá.

Só biblioteca padrão. Nenhuma ferramenta é obrigatória: `--ferramentas` mostra
a ordem de cada tipo, o que está instalado e como instalar o que falta. O que
ainda não é Rust e o que fica para depois está em `analise/plans.md`.

### `transcricao/transcrever.py` — transcrição local

Transcreve áudio ou vídeo com faster-whisper sem enviar nada para a internet.
Vídeos têm o áudio extraído com ffmpeg antes; a saída pode ser `txt`, `srt` ou
`vtt`. Usa GPU (CUDA) quando disponível e cai para CPU automaticamente.

```bash
python3 transcricao/transcrever.py ARQUIVO
python3 transcricao/transcrever.py ARQUIVO -m medium -l pt
python3 transcricao/transcrever.py ARQUIVO -o legendas.srt --formato srt
```

Requer: `ffmpeg`.

### `transcricao/transcrever_videos.py` — transcrição de vários vídeos

Transcreve uma pasta inteira ou vários vídeos de uma vez com o Whisper já
instalado na máquina (`openai-whisper`, na GPU quando houver). Lista o que
encontrou, pergunta "Deseja prosseguir?" e grava um `.txt` com o mesmo nome ao
lado de cada vídeo. Quem já tem o `.txt` é pulado, então rodar de novo continua
de onde parou. De uma pasta entram só os vídeos que estão direto nela.

```bash
python3 transcricao/transcrever_videos.py PASTA
python3 transcricao/transcrever_videos.py video1.mp4 video2.mkv OUTRA_PASTA
python3 transcricao/transcrever_videos.py PASTA -m base -l pt
```

Não cria `.env`. Requer: `openai-whisper` (`pip install openai-whisper`) e `ffmpeg`.

### `transcricao/mapear_historia.py` — mapa da história de uma pasta de transcrições

Lê todas as transcrições (`.txt`) de uma pasta, em ordem de nome, e monta o
mapa da história que os vídeos contam: resumo, linha do tempo, personagens,
termos que se repetem, temas e pontas soltas. Usa dois modelos locais do
Ollama: um leve tira notas das transcrições em lotes e um maior junta as notas
no mapa. Cada afirmação cita o número do vídeo (`#12`), e o índice no fim do
mapa diz qual arquivo é cada número. Se houver um `.description` ao lado do
`.txt`, como grava o `baixar_tiktok.py`, ele entra junto.

```bash
python3 transcricao/mapear_historia.py PASTA
python3 transcricao/mapear_historia.py PASTA --saida OUTRA_PASTA
python3 transcricao/mapear_historia.py PASTA --modelo-notas gemma4:e4b --modelo-sintese gemma4:12b
```

Grava `mapa-da-historia.md` e as notas de cada lote em `PASTA/mapa-da-historia/`.
Se as notas somadas não couberem no contexto do modelo do mapa, antes elas são
condensadas em grupos. Nota já tirada é pulada, então rodar de novo continua de
onde parou. Não pergunta nada. O mapa sai de um modelo local, que pode ligar
coisas que os vídeos não ligam: confira pelo número citado.

Só biblioteca padrão. Requer: Ollama rodando local, com os modelos
`gemma4:12b` e `qwen3.6:35b-a3b` (ou os que você indicar).

### `youtube/` — pipeline de pós-produção com IA local

Três scripts encadeados que preparam um vídeo bruto para edição no Filmcraft e
geram os materiais de publicação, tudo com modelos rodando localmente
(faster-whisper, Ollama, SD-Turbo). A pasta do projeto fica em
`~/Vídeos/Projetos/<nome>/` e cada etapa salva o próprio resultado nela.

1. **`editar_video.py VIDEO`** — transcreve o vídeo, pede a um LLM local
   (Ollama) um plano de edição no estilo do canal (jump cuts, zooms, legendas,
   efeitos sonoros e trilha) e gera `projeto.fcproj` com os cortes já montados
   na timeline do Filmcraft, a partir de um modelo de projeto otimizado.
   Salva `transcricao.json`, `plano_edicao.json`, `legendas.srt` e
   `notas_edicao.txt`. Nada é renderizado: a decisão final fica com o editor.
2. **`gerar_descricao.py PASTA_DO_PROJETO`** — escreve a descrição do YouTube
   (parágrafo, hashtags e capítulos com os tempos recalculados para a timeline
   já cortada) em `descricao.txt`. Só biblioteca padrão.
3. **`gerar_thumbnail.py PASTA_DO_PROJETO`** — gera a thumbnail 1280×720 com
   fundo criado por SD-Turbo na GPU e o personagem fixo do canal recortado
   (`rembg`). Pergunta título, estilo e frase de impacto, ou recebe tudo pronto
   via `--contexto contexto.json` para rodar sem interação.

```bash
python3 youtube/editar_video.py video.mp4 --whisper medium --llm gemma4:12b
python3 youtube/gerar_descricao.py ~/Vídeos/Projetos/meu-video
python3 youtube/gerar_thumbnail.py ~/Vídeos/Projetos/meu-video
```

Requer: `ffmpeg`, Ollama rodando em `localhost:11434`; GPU NVIDIA para a
thumbnail; `xdotool`/`wmctrl` opcionais para abrir o projeto no Filmcraft.

### `receptor_saude_kdeconnect/receptor.py` — dados de saúde via KDE Connect

Fica aguardando o celular aparecer na rede (`kdeconnect-cli`) e, quando o app
do relógio exporta arquivos `.json`/`.csv` para a pasta de Downloads via
compartilhamento do KDE Connect, copia e organiza tudo em `dados_recebidos/`
com data e hora.

```bash
python3 receptor_saude_kdeconnect/receptor.py
```

Requer: KDE Connect pareado com o celular.

### `windows/instalar_windows_vm.py` — instalar o Windows numa partição real

Instala o Windows 10/11 numa partição de outro disco do PC sem pendrive e sem
sair do Linux: o instalador roda numa VM do virt-manager (UEFI, Secure Boot e
TPM 2.0 emulados) que grava direto no disco real, e a instalação termina no PC
de verdade.

- Confere as dependências e, se faltar algo, mostra como instalar na sua distro.
- Pergunta e confirma a ISO (com conferência opcional do SHA-256 da Microsoft)
  e a partição de destino; o disco onde o Linux está rodando fica bloqueado.
- Formata a partição em NTFS (opcional), desmonta o disco e abre a VM pronta no
  virt-manager.

Passo a passo completo, do download da ISO ao debloat do Windows:
[`windows/README.md`](windows/README.md).

```bash
python3 windows/instalar_windows_vm.py              # modo guiado
python3 windows/instalar_windows_vm.py --verificar  # só confere e lista os discos
python3 windows/instalar_windows_vm.py --remover    # apaga a VM depois da instalação
```

Requer: virt-manager, virt-install, libvirt, QEMU/KVM, OVMF, swtpm e acl
(`ntfs-3g` para formatar).

### `musica/criar_musica.py` — música nova a partir de uma referência

Gera músicas novas na mesma pegada de uma referência (áudio ou vídeo) com o
ACE-Step 1.5 rodando na GPU, sem enviar nada para a internet. Mede duração, BPM
e tom da referência, sobe a API do ACE-Step na porta 8011 e a derruba no fim.
A referência é só guia de estilo. Os WAV vão para `musica/saida/<nome>/`, com
um `.json` que guarda os parâmetros e a semente de cada versão. `refazer` gera
de novo apenas um trecho de um WAV e salva ao lado, como `-refeito-N.wav`.

```bash
python3 musica/criar_musica.py REFERENCIA --estilo "pagode, cavaquinho, voz masculina" --letra letra.txt
python3 musica/criar_musica.py REFERENCIA --estilo "..." --instrumental --versoes 4 --duracao 120
python3 musica/criar_musica.py refazer musica/saida/x/x-v2.wav --de 30 --ate 45
```

Outras opções: `--bpm`, `--tom "F# minor"`, `--semente`, `--idioma` (padrão
`pt`), `--modelo xl`, `-o PASTA` e `--acestep PASTA`. O tom medido é uma
estimativa: confira e corrija com `--tom` se preciso. Feche o que estiver
usando a GPU antes de gerar.

Só biblioteca padrão. Requer: GPU NVIDIA (testado numa RTX 3060 de 12 GB),
`ffmpeg`, `uv` e o ACE-Step 1.5 em `~/dev/ACE-Step-1.5` (ou `ACESTEP_DIR`):
`git clone https://github.com/ACE-Step/ACE-Step-1.5.git ~/dev/ACE-Step-1.5 && cd ~/dev/ACE-Step-1.5 && uv sync`.

### `musica/criar-musica-rs/` — janela para o `criar_musica.py`

Interface em Rust/egui, no mesmo estilo do `conversor`: menu para gerar música ou
refazer um trecho, prévia do comando, saída ao vivo e botão de cancelar, que
libera a GPU. Para criar outra interface assim:
[`docs/guia-interface-rust.md`](docs/guia-interface-rust.md).

```bash
cargo build --release --manifest-path musica/criar-musica-rs/Cargo.toml
./musica/criar-musica-rs/target/release/criar-musica
```

Requer: Rust (`cargo`) para compilar, mais o que o `criar_musica.py` pede.

### `rede/portas.py` — portas abertas e conexões de rede

Lista as portas TCP/UDP escutando com o processo dono (`ss`), bloqueia ou libera
portas no `ufw`, encerra o processo de uma porta e lista, liga, desliga ou apaga
conexões do NetworkManager (`nmcli`). Com `--llm MODELO`, o Ollama local diz o
que cada linha provavelmente é e se merece atenção. Só biblioteca padrão.

```bash
python3 rede/portas.py portas --sudo --llm gemma4:12b
python3 rede/portas.py firewall bloquear 8080 --proto tcp
python3 rede/portas.py conexao desligar "Conexão cabeada 1"
```

### `rede/tor.py` — o Tor comum das ferramentas

O Baixar vídeo, o Baixar site (com a busca profunda) e a Implantação segura usam
o mesmo Tor, com quatro garantias:

1. Tudo o que a ferramenta pede para fora (sites, bases, APIs, WHOIS, DNS) sai
   pelo Tor: quem recebe vê o IP de saída do Tor.
2. O nome é resolvido na saída do Tor (SOCKS5 com o nome, `socks5h://`, DNS sobre
   HTTPS pelo Tor): nem a consulta DNS sai da máquina.
3. Usa o Tor do sistema na 9050 (com a porta de controle 9051) ou sobe um
   próprio, que fecha no fim e no cancelamento; a rota de cada circuito aparece
   na tela, com o IP de entrada e o de saída.
4. Nada sai por fora do Tor: só HTTP e HTTPS (um redirecionamento para `ftp://`
   não sai direto), e programa que não usa o SOCKS (ffmpeg, rtmpdump) fica
   proibido.

Ficam de fora só os serviços locais (Ollama; o SearXNG, que busca do seu IP) e a
instalação de dependências (pip, Chromium), que não revelam o alvo. Requer `tor`.
Só biblioteca padrão.

### `seguranca/implantacao_segura.py` — como implantar um produto sem falha de segurança

Para estudar a implantação de um produto (ex.: `cloudflared`). Junta as CVEs das
bases oficiais — NVD (pelo CPE do produto e pelo texto), CISA KEV (as exploradas
de verdade), EPSS (chance de exploração em 30 dias) e OSV.dev (pacote e versão
corrigida, inclusive os avisos GHSA do GitHub) — e busca no SearXNG local
vulnerabilidades, ataques e abusos, guias de hardening e o que o produto de
proteção (`--protecao`, padrão Check Point CloudGuard) diz do produto. Lê as
páginas achadas, a LLM pequena (`--notas`, padrão `gemma4:e4b`) tira os fatos de
cada uma e a grande (`--llm`, padrão `gemma4:12b`) escreve o relatório em pontos,
com a fonte de cada ponto: resumo, vulnerabilidades, ameaças, checklist de
implantação, o que o produto de proteção cobre e lacunas. Um modelo por vez na GPU.

Em `<destino>/<produto>/` (padrão do destino: `./implantacao-segura`) ficam
`01_vulnerabilidades.md`, `02_busca.md`, `03_notas.md`, `RELATORIO.md` e `dados/`
(o bruto e o texto mandado à LLM). Rodar de novo reaproveita as páginas já
anotadas. Página que barra o pedido comum (403, 406, 429, 503) é pedida de novo
como um Chrome de verdade, pelo `curl_cffi`, instalado num ambiente temporário só
quando um site barra e apagado no fim; a que barra até isso (o desafio JavaScript
do Cloudflare, por exemplo) passa a vez à próxima. Para fora vai só o nome dos
produtos (às bases e, pelo SearXNG, aos buscadores); as páginas são baixadas do
seu IP. Com `--tor`, as páginas e as bases passam pela rede Tor e a rota de cada
circuito aparece na tela: elas veem o IP de saída do Tor, e nem o DNS desses
pedidos sai da máquina. A busca do SearXNG e a instalação do `curl_cffi` continuam
saindo do seu IP. Precisa do SearXNG (o do Alfred, em `localhost:8889`, ou
`SEARXNG_URL`) e do Ollama; com `--tor`, do `tor`. Só biblioteca padrão, mais o
`curl_cffi` quando um site barra.

```bash
python3 seguranca/implantacao_segura.py cloudflared
python3 seguranca/implantacao_segura.py -o ~/Estudos --paginas 40 --protecao "Check Point CloudGuard" nginx
python3 seguranca/implantacao_segura.py --tor cloudflared
```

### `interfaces/` — janelas para as demais ferramentas

Uma janela por pasta, em Rust/egui, no mesmo estilo do `conversor`: menu com as
ferramentas, formulário, prévia do comando, console e linha **Responder** para
as perguntas dos scripts. Os scripts rodam a partir da sua pasta pessoal.

| Comando | Pasta |
|---------|-------|
| `analisar` | `analise/` |
| `baixar` | `download/` |
| `transcrever` | `transcricao/` |
| `youtube-ia` | `youtube/` |
| `saude` | `receptor_saude_kdeconnect/` |
| `instalar-windows` | `windows/` |
| `utilitarios` | `utilitarios/` |
| `portas` | `rede/` |
| `implantacao` | `seguranca/` |
| `conversor` | `convert/` (janela própria) |
| `criar-musica` | `musica/` (janela própria) |

```bash
cargo build --release --manifest-path interfaces/Cargo.toml
```

## Como os scripts lidam com dependências

Scripts que precisam de bibliotecas externas criam um ambiente virtual
temporário (`.env/` ao lado do script), instalam o necessário, executam e
apagam o ambiente ao final, mesmo em caso de erro. Isso mantém o sistema
limpo e evita conflitos entre versões. Scripts que só usam a biblioteca
padrão (ou pacotes do sistema, como o PyQt6) rodam direto.

## Requisitos gerais

- Linux com Python 3.10+ e `python3-venv`
- `ffmpeg` e `ffprobe`
- Requisitos específicos listados em cada ferramenta acima

## Autor

Pedro Henrique Netto dos Santos — criador do canal Mister Netto, para o qual
o pipeline de pós-produção foi desenhado.
