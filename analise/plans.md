# ler_arquivo.py — planos

O que o `ler_arquivo.py` ainda não faz em Rust e o que fica para depois. Cada tarefa aberta é um item com `#todo`.

## Estado em 02/12/2026

O MVP é um script em Python, só com a biblioteca padrão. Ele descobre o tipo do arquivo e tenta as ferramentas do
tipo em ordem: a de Rust primeiro, a reserva depois. `python3 analise/ler_arquivo.py --ferramentas` mostra a ordem
e o que está instalado.

Nesta máquina o `pdf-oxide` 0.3.78 está instalado desde 02/12/2026 e é ele que lê os PDFs. O binário tem 27 MB.
O `anytomd` não está instalado: DOCX, PPTX, XLSX, XLS e HTML rodam pela reserva.

| Tipo | Rust, quando instalada | Reserva do MVP | Linguagem da reserva |
|------|------------------------|----------------|----------------------|
| Texto e código | não há | leitura direta | Python |
| PDF | `pdf-oxide` | `pdftotext` | C++ |
| DOCX, PPTX, XLSX | `anytomd` | zip e XML lidos no próprio script | Python |
| XLS | `anytomd` | `libreoffice`, só a primeira planilha | C++ |
| HTML | `anytomd` | marcação tirada no próprio script | Python |
| DOC, PPT, RTF | não há | `libreoffice` | C++ |
| ODT, ODS, ODP, EPUB | não há | zip e XML lidos no próprio script | Python |
| Imagem | não há | `analisar_imagem.py`, com `tesseract` e `ffmpeg` | Python, C++ e C |
| Áudio e vídeo | não há | `ffprobe`, só duração e faixas | C |
| ZIP e TAR | não há | `zipfile` e `tarfile` | Python |
| 7z, RAR, GZ, BZ2, XZ, ZST | não há | `7z` | C++ |
| Tipo do arquivo | não há | assinatura no próprio script e `file` | Python e C |

A pesquisa de 01/12/2026 também achou o `kreuzberg-cli`, um binário em Rust que lê 75 formatos. Pedro escolheu a
cadeia leve no lugar dele: o `kreuzberg-cli` embute o PDFium, que soma 25 MB só para PDF.

## Passar para Rust

- #todo Portar o `ler_arquivo.py`, hoje em Python, para um binário em Rust (`ler-arquivo`) com a mesma linha de
  comando e o mesmo JSON. Cobre a escolha da ferramenta, a paginação e os leitores que hoje são Python: DOCX,
  PPTX, XLSX, ODT, ODS, ODP, EPUB, HTML, ZIP e TAR. Crates a avaliar: `zip`, `quick-xml`, `calamine` (XLSX, XLS e
  ODS) e `infer` (tipo pelo conteúdo, no lugar do `file`).
- #todo Conferir o `pdf-oxide` em PDFs reais: extrato, contrato em duas colunas, PDF com senha. Em 02/12/2026 ele
  rodou em quatro PDFs gerados pelo LibreOffice, pelo comando `pdf-oxide markdown ARQUIVO`. Em 13 e em 6 páginas de
  texto saíram as mesmas palavras do `pdftotext`, e a tabela saiu como tabela. O `pdf-oxide text` não serve: o
  formato `plain` junta linhas e o `lines` separa as células da tabela em linhas soltas. Defeitos vistos no
  `markdown`: some o ponto final depois de um trecho em negrito, texto em fonte de largura fixa sai entre cercas de
  código, e o cabeçalho de uma tabela com coluna vazia sai uma coluna para a esquerda.
- #todo Instalar o `anytomd` (`cargo install anytomd`) e conferir DOCX, PPTX, XLSX, XLS e HTML contra a reserva.
  Esse caminho também nunca rodou. O script nunca passa `--gemini`: essa opção manda as imagens do documento para
  fora da máquina.
- #todo Achar ferramenta em Rust para DOC, PPT e RTF. A pesquisa de 01/12/2026 não achou nenhuma, e o
  `libreoffice` é a dependência mais pesada da cadeia.
- #todo Trocar o `7z` e os módulos `zipfile` e `tarfile` por uma ferramenta em Rust para listar compactados. O
  `ouch` é candidato, ainda não avaliado.
- #todo Trocar o `ffprobe` por leitura da ficha de áudio e vídeo em Rust.
- #todo Portar o `analisar_imagem.py` para Rust. Ele depende do Ollama, do `tesseract` e do `ffmpeg`.

## Depois do MVP

- #todo OCR de PDF digitalizado. Hoje o leitor avisa que o PDF não tem texto e mostra só os trechos legíveis. O
  `pdf-oxide` tem os comandos `classify` e `auto`, que separam página de texto de página digitalizada. Ainda não
  foram avaliados.
- #todo Transcrever o áudio ou o vídeo recebido. Hoje sai só a ficha e o caminho do `transcricao/transcrever.py`.
- #todo Guardar o texto extraído entre uma página e outra. Hoje cada página extrai o arquivo inteiro de novo.
- #todo XLSX: mostrar o nome de cada planilha e a data como data. Hoje sai "Planilha 1" e o número de série.
- #todo XLS pela reserva: ler todas as planilhas. O `libreoffice` converte só a primeira para CSV.
- #todo ODS: repetir o valor de uma célula que vale por várias colunas. Hoje ele aparece uma vez.
- #todo EPUB: seguir a ordem do sumário. Hoje os capítulos saem na ordem em que estão no zip.
- #todo Ler e-mail (`.eml`, `.msg`) e listar as tabelas de um banco SQLite.
- #todo Incluir o `ler_arquivo.py` na janela `analisar` de `interfaces/`.

## Não verificado

- Imagem de ponta a ponta. A conversão de GIF para PNG e a detecção do tipo foram testadas. A chamada ao
  `analisar_imagem.py` não rodou, para não ocupar a placa de vídeo.
- PPT antigo. Não havia arquivo de teste.
- macOS. Os testes rodaram só no Linux.
