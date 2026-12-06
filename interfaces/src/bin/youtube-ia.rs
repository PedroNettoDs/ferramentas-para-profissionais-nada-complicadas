// Janela das ferramentas: YouTube.
use interfaces::{abrir, Ferramenta, campo, obrigatorio, Tipo};

fn main() -> eframe::Result<()> {
    abrir("YouTube", vec![
        Ferramenta {
            nome: "Editar vídeo",
            descricao: "Transcreve, planeja os cortes e gera o projeto do Filmcraft.",
            programa: "python3",
            script: "youtube/editar_video.py",
            campos: vec![
                obrigatorio("Vídeo", "", Tipo::Arquivo, ""),
                campo("Modelo whisper", "--whisper", Tipo::Texto, "small"),
                campo("Idioma", "--idioma", Tipo::Texto, "pt"),
                campo("Modelo do Ollama", "--llm", Tipo::Texto, "gemma4:12b"),
            ],
        },
        Ferramenta {
            nome: "Gerar descrição",
            descricao: "Descrição com capítulos a partir da pasta do projeto.",
            programa: "python3",
            script: "youtube/gerar_descricao.py",
            campos: vec![
                obrigatorio("Pasta do projeto", "", Tipo::Pasta, "~/Vídeos/Projetos/<nome>"),
                campo("Modelo do Ollama", "--llm", Tipo::Texto, "gemma4:12b"),
            ],
        },
        Ferramenta {
            nome: "Gerar thumbnail",
            descricao: "Responda título, estilo e frase na linha Responder, ou dê um JSON.",
            programa: "python3",
            script: "youtube/gerar_thumbnail.py",
            campos: vec![
                obrigatorio("Pasta do projeto", "", Tipo::Pasta, "~/Vídeos/Projetos/<nome>"),
                campo("Contexto JSON", "--contexto", Tipo::Arquivo, "opcional"),
            ],
        },
    ])
}
