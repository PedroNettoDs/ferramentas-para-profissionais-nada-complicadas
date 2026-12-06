// Janela das ferramentas: Transcrição.
use interfaces::{abrir, Ferramenta, campo, obrigatorio, Tipo};

fn main() -> eframe::Result<()> {
    abrir("Transcrição", vec![
        Ferramenta {
            nome: "Transcrever um arquivo",
            descricao: "faster-whisper local.",
            programa: "python3",
            script: "transcricao/transcrever.py",
            campos: vec![
                obrigatorio("Arquivo", "", Tipo::Arquivo, "áudio ou vídeo"),
                campo("Saída", "-o", Tipo::Salvar, "vazio = ao lado do original"),
                campo("Modelo", "-m", Tipo::Escolha(&["", "tiny", "base", "small", "medium", "large-v3"]), ""),
                campo("Idioma", "-l", Tipo::Texto, "vazio = detectar"),
                campo("Formato", "--formato", Tipo::Escolha(&["txt", "srt", "vtt"]), ""),
                campo("Dispositivo", "--dispositivo", Tipo::Escolha(&["", "cpu", "cuda", "auto"]), ""),
            ],
        },
        Ferramenta {
            nome: "Transcrever vários vídeos",
            descricao: "openai-whisper do sistema. Confirme na linha Responder (s).",
            programa: "python3",
            script: "transcricao/transcrever_videos.py",
            campos: vec![
                obrigatorio("Vídeos e pastas", "", Tipo::Varios, "um por linha"),
                campo("Modelo", "-m", Tipo::Escolha(&["", "tiny", "base", "small", "medium", "large-v3", "turbo"]), ""),
                campo("Idioma", "-l", Tipo::Texto, "vazio = detectar"),
                campo("Minutos por fatia", "--fatia-minutos", Tipo::Texto, "10 (0 desliga)"),
            ],
        },
        Ferramenta {
            nome: "Mapear a história",
            descricao: "Mapa da história de uma pasta de transcrições (Ollama).",
            programa: "python3",
            script: "transcricao/mapear_historia.py",
            campos: vec![
                obrigatorio("Pasta", "", Tipo::Pasta, "com os .txt"),
                campo("Saída", "--saida", Tipo::Pasta, "vazio = PASTA/mapa-da-historia"),
                campo("Modelo das notas", "--modelo-notas", Tipo::Texto, "gemma4:12b"),
                campo("Modelo do mapa", "--modelo-sintese", Tipo::Texto, "qwen3.6:35b-a3b"),
            ],
        },
    ])
}
