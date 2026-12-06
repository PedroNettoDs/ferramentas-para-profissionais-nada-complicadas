// Janela das ferramentas: Windows.
use interfaces::{abrir, Ferramenta, campo, Tipo};

fn main() -> eframe::Result<()> {
    abrir("Windows", vec![
        Ferramenta {
            nome: "Instalar Windows em partição",
            descricao: "Pode FORMATAR a partição escolhida: leia cada pergunta antes de responder.",
            programa: "python3",
            script: "windows/instalar_windows_vm.py",
            campos: vec![
                campo("ISO", "--iso", Tipo::Arquivo, "vazio = o script pergunta"),
                campo("Partição", "--particao", Tipo::Texto, "vazio = o script pergunta"),
                campo("SHA-256", "--sha256", Tipo::Texto, "opcional"),
                campo("Nome da VM", "--nome", Tipo::Texto, ""),
                campo("Memória (MiB)", "--memoria", Tipo::Texto, ""),
                campo("vCPUs", "--cpus", Tipo::Texto, ""),
                campo("Só verificar", "--verificar", Tipo::Marca, ""),
                campo("Remover a VM", "--remover", Tipo::Marca, ""),
            ],
        },
    ])
}
