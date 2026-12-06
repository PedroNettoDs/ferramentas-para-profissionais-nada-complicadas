// Janela das ferramentas: Portas e conexões de rede.
use interfaces::{abrir, Ferramenta, campo, lembrado, obrigatorio, Tipo};

fn main() -> eframe::Result<()> {
    abrir("Portas e rede", vec![
        Ferramenta {
            nome: "Portas abertas",
            descricao: "Portas TCP/UDP escutando e o processo dono. Com modelo, a LLM local dá o veredito.",
            programa: "python3",
            script: "rede/portas.py",
            campos: vec![
                campo("Comando", "", Tipo::Escolha(&["portas"]), ""),
                campo("Ver processos de root (pede senha)", "--sudo", Tipo::Marca, ""),
                lembrado("Modelo da LLM", "--llm", Tipo::Texto, "vazio = sem veredito; ex.: gemma4:12b"),
            ],
        },
        Ferramenta {
            nome: "Firewall (ufw)",
            descricao: "Ver, bloquear ou liberar uma porta no ufw. Pede a senha do sudo.",
            programa: "python3",
            script: "rede/portas.py",
            campos: vec![
                campo("Comando", "", Tipo::Escolha(&["firewall"]), ""),
                campo("Ação", "", Tipo::Escolha(&["status", "bloquear", "liberar"]), ""),
                campo("Porta", "", Tipo::Texto, "ex.: 8080 (não precisa no status)"),
                campo("Protocolo", "--proto", Tipo::Escolha(&["", "tcp", "udp"]), "vazio = os dois"),
            ],
        },
        Ferramenta {
            nome: "Encerrar processo da porta",
            descricao: "Mostra quem escuta na porta e, se você confirmar, encerra.",
            programa: "python3",
            script: "rede/portas.py",
            campos: vec![
                campo("Comando", "", Tipo::Escolha(&["encerrar"]), ""),
                obrigatorio("Porta", "", Tipo::Texto, "ex.: 8080"),
            ],
        },
        Ferramenta {
            nome: "Conexões de rede (nmcli)",
            descricao: "Conexões e dispositivos do NetworkManager. Com modelo, a LLM local dá o veredito.",
            programa: "python3",
            script: "rede/portas.py",
            campos: vec![
                campo("Comando", "", Tipo::Escolha(&["conexoes"]), ""),
                lembrado("Modelo da LLM", "--llm", Tipo::Texto, "vazio = sem veredito; ex.: gemma4:12b"),
            ],
        },
        Ferramenta {
            nome: "Gerir conexão (nmcli)",
            descricao: "Ligar, desligar, apagar ou ver os detalhes de uma conexão pelo nome.",
            programa: "python3",
            script: "rede/portas.py",
            campos: vec![
                campo("Comando", "", Tipo::Escolha(&["conexao"]), ""),
                campo("Ação", "", Tipo::Escolha(&["detalhes", "ligar", "desligar", "apagar"]), ""),
                obrigatorio("Nome", "", Tipo::Texto, "como aparece em Conexões de rede"),
            ],
        },
        Ferramenta {
            nome: "Perguntar sobre porta ou conexão",
            descricao: "Faz o checkup (processo, pacote, docker, libvirt, rotas) e pergunta à LLM local.",
            programa: "python3",
            script: "rede/portas.py",
            campos: vec![
                campo("Comando", "", Tipo::Escolha(&["perguntar"]), ""),
                obrigatorio("Porta ou conexão", "", Tipo::Texto, "ex.: 8080 ou vethe64ba48"),
                campo("Pergunta", "", Tipo::Texto, "vazio = de onde vem, o que faz e se é seguro"),
                lembrado("Modelo da LLM", "--llm", Tipo::Texto, "vazio = só o checkup; ex.: gemma4:12b"),
            ],
        },
    ])
}
