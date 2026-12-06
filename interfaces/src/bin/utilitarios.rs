// Janela das ferramentas: Utilitários.
use interfaces::{abrir, Ferramenta, campo, Tipo};

fn main() -> eframe::Result<()> {
    abrir("Utilitários", vec![
        Ferramenta {
            nome: "Autocomplete do ssh",
            descricao: "Liga ou desliga no ~/.zshrc o autocomplete de usuário e host.",
            programa: "bash",
            script: "utilitarios/ssh-complete.sh",
            campos: vec![
                campo("Ação", "", Tipo::Escolha(&["status", "on", "off"]), ""),
            ],
        },
    ])
}
