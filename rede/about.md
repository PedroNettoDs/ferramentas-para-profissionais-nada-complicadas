# rede/

Ferramentas de rede da máquina e o Tor comum das outras ferramentas.

## Arquivos

- `portas.py`: portas escutando (`ss`) com o processo dono, regras do `ufw`, encerrar o processo de uma porta e
  conexões do NetworkManager (`nmcli`), com veredito opcional do Ollama. `Portas.desktop` abre a janela.
- `tor.py`: o Tor comum. Usado pelo `download/baixar_vid.py`, pelo `download/baixar_site.py` (e a
  `download/busca_profunda.py` dele) e pelo `seguranca/implantacao_segura.py`, que o importam com
  `sys.path.insert(0, <repositório>/rede)`. Só biblioteca padrão.

## `tor.py`

- `rede_tor()`: usa o Tor do sistema na 9050 quando a porta de controle 9051 também responde; senão sobe um
  próprio em portas livres, espera o bootstrap e o encerra ao sair (fim, erro ou Ctrl+C). Entrega
  `socks5h://127.0.0.1:PORTA` e, enquanto roda, `mostrar_rotas()` imprime cada circuito usado: entrada, meio e
  saída, com IP e país.
- `via_tor(tor, host, porta, timeout)`: socket TCP pelo SOCKS5, mandando o nome (não o IP) para o Tor resolver
  na saída. `tor` é a tupla `(host, porta)` do SOCKS.
- `abridor(tor)`: um `urllib` (redirecionamentos, erros HTTP) com cada conexão aberta por `via_tor`. Só HTTP e
  HTTPS e sem o proxy do ambiente.
- `dns(abrir, nome, tipo)`: consulta DNS por DNS sobre HTTPS (Cloudflare, JSON) e devolve as linhas no formato
  do `dig +noall +answer`. Com `abrir = abridor(tor).open`, vai pelo Tor.

## Contrato

As quatro garantias de toda opção de Tor estão no `CLAUDE.md` do projeto: tudo para fora pelo Tor, nome
resolvido na saída, Tor do sistema ou próprio com a rota na tela, e nada por fora do Tor (só HTTP e HTTPS;
ffmpeg e rtmpdump proibidos). Serviço que recusa a saída do Tor vira falha anotada, sem tentativa direta.
