// Janela das ferramentas: Segurança.
use interfaces::{abrir, Ferramenta, campo, lembrado, obrigatorio, Tipo};

fn main() -> eframe::Result<()> {
    abrir("Implantação segura", vec![
        Ferramenta {
            nome: "Como implantar sem falha de segurança",
            descricao: "CVEs das bases oficiais (NVD, CISA KEV, EPSS, OSV), notícias e guias achados pelo \
                        SearXNG local e um relatório em pontos escrito pela LLM local, com a fonte de cada ponto.",
            programa: "python3",
            script: "seguranca/implantacao_segura.py",
            campos: vec![
                obrigatorio("Produto", "", Tipo::Texto, "ex.: cloudflared, nginx, Kubernetes"),
                lembrado("Destino", "-o", Tipo::Pasta,
                         "vazio = ~/implantacao-segura; o relatório fica em <destino>/<produto>/"),
                lembrado("Produto de proteção", "--protecao", Tipo::Texto, "vazio = Check Point CloudGuard"),
                campo("Páginas lidas", "--paginas", Tipo::Texto, "vazio = 24; cada página nova leva uns 5 a 20 s"),
                campo("Passar pela rede Tor (os sites e as bases não veem seu IP; mostra a rota)", "--tor",
                      Tipo::Marca, ""),
                lembrado("Modelo das notas", "--notas", Tipo::Texto, "vazio = gemma4:e4b"),
                lembrado("Modelo do relatório", "--llm", Tipo::Texto, "vazio = gemma4:12b"),
            ],
        },
    ])
}
