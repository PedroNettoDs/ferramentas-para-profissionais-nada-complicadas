// Janela das ferramentas: Saúde.
use interfaces::{abrir, Ferramenta};

fn main() -> eframe::Result<()> {
    abrir("Saúde", vec![
        Ferramenta {
            nome: "Receber dados do celular",
            descricao: "Espera o celular via KDE Connect. Use Cancelar para parar.",
            programa: "python3",
            script: "receptor_saude_kdeconnect/receptor.py",
            campos: vec![],
        },
    ])
}
