// Janela das ferramentas: Downloads.
use interfaces::{abrir, Ferramenta, campo, lembrado, obrigatorio, Tipo};

fn main() -> eframe::Result<()> {
    abrir("Downloads", vec![
        Ferramenta {
            nome: "Baixar vídeos",
            descricao: "Baixa vídeos com yt-dlp. Com Tor, a rota de cada circuito aparece na saída.",
            programa: "python3",
            script: "download/baixar_vid.py",
            campos: vec![
                campo("URLs", "", Tipo::Varios, "uma por linha"),
                campo("Lista de URLs", "-f", Tipo::Arquivo, "opcional"),
                campo("Destino", "-o", Tipo::Pasta, "vazio = sua pasta pessoal"),
                campo("Resolução máxima", "-q", Tipo::Texto, "altura em pixels, ex.: 720; vazio = melhor"),
                campo("Usar cookies do navegador (evita bloqueio do YouTube)", "--cookies", Tipo::Marca, ""),
                campo("Navegador", "--navegador",
                      Tipo::Escolha(&["", "chrome", "firefox", "edge", "brave", "opera", "vivaldi", "safari"]),
                      "escolher um já usa os cookies dele"),
                campo("Passar pela rede Tor", "--tor", Tipo::Marca, "mostra a rota, salto a salto"),
            ],
        },
        Ferramenta {
            nome: "Baixar do TikTok",
            descricao: "Um perfil inteiro ou um vídeo só.",
            programa: "python3",
            script: "download/baixar_tiktok.py",
            campos: vec![
                obrigatorio("Perfil ou URL", "", Tipo::Texto, "@usuario ou URL"),
                campo("Destino", "-o", Tipo::Pasta, "vazio = a partir da sua pasta pessoal"),
            ],
        },
        Ferramenta {
            nome: "Baixar site",
            descricao: "Salva o HTML e os arquivos de um site; segue encurtadores (t.co, bit.ly) até o destino.",
            programa: "python3",
            script: "download/baixar_site.py",
            campos: vec![
                obrigatorio("Endereço", "", Tipo::Texto, "https://www.exemplo.com/ ou link encurtado"),
                campo("Destino", "-o", Tipo::Pasta, "vazio = ~/<domínio>; a busca profunda cria <destino>/<link>/"),
                campo("Limite de páginas", "--limite", Tipo::Texto, "vazio = o site inteiro"),
                campo("Respeitar robots.txt", "--respeitar-robots", Tipo::Marca, ""),
                campo("Passar pela rede Tor (o site não vê seu IP; mostra a rota)", "--tor", Tipo::Marca, ""),
                campo("Navegador de verdade: roda o JavaScript e passa pelo Cloudflare (baixa 700 MB na 1ª vez)",
                      "--navegador", Tipo::Marca, ""),
                campo("Busca profunda: domínio, dono, hospedagem, certificado, tráfego, conteúdo e relatório da LLM",
                      "--profunda", Tipo::Marca, ""),
                campo("Explorar: rola a página e clica em \"próxima\" e \"carregar mais\"; liga o Chromium; na dúvida, IA local",
                      "--explorar", Tipo::Marca, ""),
                lembrado("Modelo da LLM", "--llm", Tipo::Texto,
                         "Ollama local, no Explorar e na busca profunda; vazio = gemma4:12b"),
            ],
        },
    ])
}
