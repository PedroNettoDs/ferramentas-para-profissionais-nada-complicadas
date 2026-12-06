# seguranca/

Estudo de implantação segura de um produto (ex.: `cloudflared`): coleta o que se sabe de vulnerabilidades,
ataques e boas práticas e escreve um relatório em pontos com a LLM local.

## Arquivos

- `implantacao_segura.py`: o trabalho, usável sozinho no terminal. Só biblioteca padrão, mais o `curl_cffi`
  quando um site barra (instalado num ambiente temporário, apagado no fim).
- `Implantacao.desktop`: atalho que abre a janela `interfaces/target/release/implantacao`
  (campos em `interfaces/src/bin/implantacao.rs`).

## Fluxo do `implantacao_segura.py`

1. **Bases oficiais**: NVD (pares fornecedor:produto do CPE, pelo nome exato ou pelos mais citados na busca
   por texto, e as CVEs desses CPEs; pela busca por texto, só as que o NVD ainda não analisou, porque as já
   analisadas fora desses CPEs são de outro produto), CISA KEV (exploradas de verdade), EPSS (chance de
   exploração em 30 dias) e OSV.dev (para as 30 primeiras: aliases GHSA/GO e versão corrigida dos pacotes cujo
   nome cita o produto). Ordem: KEV, depois as confirmadas pelo CPE, depois as só citadas no texto; em cada
   grupo, a nota CVSS. Sem chave, o NVD aceita 5 pedidos a cada 30 s: o script espera 6,5 s entre eles.
   Saída: `01_vulnerabilidades.md`.
2. **Busca**: consultas fixas (`CONSULTAS`) no SearXNG local, em quatro grupos: vulnerabilidade, ameaça,
   implantação e proteção. Fica o resultado que cita o produto (no grupo proteção, o que cita o produto de
   proteção). Saída: `02_busca.md`.
3. **Notas**: até `--paginas` páginas lidas, revezando os grupos, no máximo 2 por site, sem PDF nem redes
   sociais (`PULAR`). A que barra o pedido comum (`BLOQUEIO`: 403, 406, 429, 503) é pedida de novo como
   Chrome (`ler_como_chrome`, curl_cffi com a impressão digital TLS de um Chrome, conferindo o IP a cada
   redirecionamento); a que não abre nem assim (desafio JavaScript do Cloudflare, vazia, só JavaScript) passa
   a vez à próxima candidata. Cada página (só IP público, HTML ou texto, 2 MB) vira até 8 fatos com tipo pela LLM pequena
   (`--notas`), em JSON pelo esquema `NOTAS_ESQUEMA`. As notas ficam em `dados/notas.jsonl` e são
   reaproveitadas pela URL na próxima rodada. Saída: `03_notas.md`.
4. **Relatório**: a LLM grande (`--llm`, `num_ctx` 16384) recebe as bases como fonte [1] e os fatos de cada
   página como fontes [2…]; a resposta é filtrada por `limpar_citacoes` (tira número de fonte que não existe).
   Saída: `RELATORIO.md`, com a lista de fontes no fim.

Um modelo por vez na GPU: o das notas é descarregado antes do relatório, e o do relatório no fim ou no
cancelamento.

Com `--tor`, `rede_tor()` (do `rede/tor.py`, o Tor comum das ferramentas) usa o Tor do sistema na 9050 ou
sobe um próprio, e mostra a rota de cada circuito. `abrir()` manda pelo Tor tudo o que não é o SearXNG nem o
Ollama: as bases e as páginas. O pedido comum vai pelo `abridor()` do `rede/tor.py` (urllib com cada conexão
aberta pelo SOCKS5 com o nome resolvido na saída; só HTTP e HTTPS, para um redirecionamento não sair
direto), e o pedido como Chrome vai pelo `socks5h://` do curl_cffi. Pelo Tor, `publico()` não resolve o nome aqui, para não vazar o
DNS: a conexão nasce na saída do Tor, longe da rede local.

## Contrato

- Entrada: `produto` (posicional; pergunta se faltar), `-o` (padrão `./implantacao-segura`), `--protecao`
  (padrão `Check Point CloudGuard`), `--paginas` (24), `--notas` (`gemma4:e4b`), `--llm` (`gemma4:12b`),
  `--tor` (desligado).
- Serviços: SearXNG em `SEARXNG_URL` (padrão `http://localhost:8889`, o do Alfred) com o formato JSON ligado;
  Ollama em `localhost:11434`.
- Para fora vai só o nome do produto e o do produto de proteção (NVD, CISA, FIRST, OSV.dev e os buscadores
  pelo SearXNG); as páginas achadas são baixadas direto do IP da máquina. Quando um site barra, o pip baixa
  o `curl_cffi` do PyPI para o ambiente temporário (`implantacao_segura_env_*` na pasta temporária).
- Com `--tor`, as bases e as páginas veem o IP de saída do Tor. Continuam saindo do IP da máquina: a busca do
  SearXNG (quem busca é o SearXNG) e o pip do `curl_cffi`.
