// Janela das ferramentas: Análise.
use interfaces::{abrir, Ferramenta, campo, obrigatorio, Tipo};

fn main() -> eframe::Result<()> {
    abrir("Análise", vec![
        Ferramenta {
            nome: "Analisar imagem",
            descricao: "Transcreve o texto de uma imagem e descreve o que ela mostra.",
            programa: "python3",
            script: "analise/analisar_imagem.py",
            campos: vec![
                obrigatorio("Imagem", "", Tipo::Arquivo, "JPEG, PNG ou WebP"),
                campo("Pergunta", "--contexto", Tipo::Texto, "o que se quer saber"),
                campo("Salvar JSON", "--json", Tipo::Salvar, "opcional"),
            ],
        },
        Ferramenta {
            nome: "Procurar conteúdo escondido",
            descricao: "Lista o que não aparece para quem só olha um site salvo.",
            programa: "python3",
            script: "analise/procurar_escondido.py",
            campos: vec![
                obrigatorio("Pasta do site", "", Tipo::Pasta, "pasta criada pelo download do site"),
            ],
        },
    ])
}
