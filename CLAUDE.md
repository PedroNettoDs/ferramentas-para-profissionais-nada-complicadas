# Regras do projeto

- Todo executável (janela em Rust etc.) ganha um atalho `.desktop` na pasta de onde ele nasce, ou seja, a pasta dos scripts que ele chama (ex.: `download/Baixar.desktop` abre `interfaces/target/release/baixar`). Use caminho absoluto no `Exec=`, `chmod 700` e `gio set <arquivo> metadata::trusted true`.
- Toda opção de Tor usa o `rede/tor.py` (`rede_tor()`, `via_tor()`, `abridor()`, `dns()`) e garante:
  1. Tudo o que a ferramenta pede para fora (sites, bases, APIs, WHOIS, DNS) sai pelo Tor: quem recebe vê o IP de saída do Tor.
  2. O nome é resolvido na saída do Tor (SOCKS5 com o nome, `socks5h://`, DNS sobre HTTPS pelo Tor): nem a consulta DNS sai da máquina.
  3. Usa o Tor do sistema na 9050 (com a porta de controle 9051) ou sobe um próprio, que fecha no fim e no cancelamento; a rota de cada circuito aparece na tela.
  4. Nada sai por fora do Tor: o abridor só fala HTTP e HTTPS (um redirecionamento para `ftp://` não sai direto) e programa que não usa o SOCKS (ffmpeg, rtmpdump) fica proibido.
  Serviço que recusa a saída do Tor vira falha anotada, nunca uma nova tentativa direta. Exceções aceitas: serviços locais (Ollama; o SearXNG, que busca do seu IP) e a instalação de dependências (pip, Chromium), que não revelam o alvo.
