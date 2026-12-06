// Interface (egui/eframe) do criar_musica.py: a menu bar troca entre os painéis
// "Gerar música" e "Refazer trecho". A janela só monta a linha de comando e
// mostra a saída ao vivo; todo o trabalho continua no script Python.
use eframe::egui;
use std::io::{BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc::{channel, Receiver, Sender};
use std::thread;

const SCRIPT: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../criar_musica.py");

enum Msg {
    Log(String),
    Concluido(String),
}

// Primeira pasta musica/saida/<nome>[-N] ainda sem geração, porque o script
// não sobrescreve.
fn pasta_livre(referencia: &Path) -> String {
    let nome = referencia.file_stem().unwrap_or_default().to_string_lossy().into_owned();
    let base = Path::new(SCRIPT).parent().unwrap().join("saida");
    let base = base.canonicalize().unwrap_or(base);
    let mut pasta: PathBuf = base.join(&nome);
    let mut n = 2;
    while pasta.join(format!("{nome}.json")).exists() {
        pasta = base.join(format!("{nome}-{n}"));
        n += 1;
    }
    pasta.to_string_lossy().into_owned()
}

fn entre_aspas(arg: &str) -> String {
    if !arg.is_empty() && arg.chars().all(|c| c.is_alphanumeric() || "-_./=".contains(c)) {
        arg.to_string()
    } else {
        format!("'{}'", arg.replace('\'', "'\\''"))
    }
}

fn repassar(leitor: impl Read + Send + 'static, tx: Sender<Msg>, ctx: egui::Context)
            -> thread::JoinHandle<()> {
    thread::spawn(move || {
        for linha in BufReader::new(leitor).lines().map_while(Result::ok) {
            let _ = tx.send(Msg::Log(linha));
            ctx.request_repaint();
        }
    })
}

// ------------------------------------------------------------------------ App

#[derive(PartialEq, Clone, Copy)]
enum Aba { Gerar, Refazer, Extrair }

struct App {
    aba: Aba,
    mostrar_servico: bool,

    referencia: String,
    estilo: String,
    instrumental: bool,
    letra: String,
    versoes: u8,
    duracao: u32,
    bpm: u32,
    tom: String,
    semente: String,
    xl: bool,
    saida: String,

    r_arquivo: String,
    r_de: f32,
    r_ate: f32,
    r_estilo: String,
    r_letra: String,

    e_video: String,
    e_saida: String,
    e_formato: String,

    idioma: String,
    log: String,
    processo: Option<thread::JoinHandle<()>>,
    pid: u32,
    rx: Option<Receiver<Msg>>,
}

impl Default for App {
    fn default() -> Self {
        Self {
            aba: Aba::Gerar,
            mostrar_servico: false,
            referencia: String::new(),
            estilo: String::new(),
            instrumental: true,
            letra: String::new(),
            versoes: 2,
            duracao: 0,
            bpm: 0,
            tom: String::new(),
            semente: String::new(),
            xl: false,
            saida: String::new(),
            r_arquivo: String::new(),
            r_de: 0.0,
            r_ate: 10.0,
            r_estilo: String::new(),
            r_letra: String::new(),
            e_video: String::new(),
            e_saida: String::new(),
            e_formato: "wav".into(),
            idioma: "pt".into(),
            log: String::new(),
            processo: None,
            pid: 0,
            rx: None,
        }
    }
}

// Linha "rótulo + campo de texto + Procurar…"; devolve o arquivo escolhido.
fn campo_arquivo(ui: &mut egui::Ui, rotulo: &str, valor: &mut String, tipo: &str,
                 extensoes: &[&str]) -> Option<PathBuf> {
    let mut escolhido = None;
    ui.horizontal(|ui| {
        ui.label(rotulo);
        ui.text_edit_singleline(valor);
        if ui.button("Procurar…").clicked() {
            if let Some(caminho) = rfd::FileDialog::new()
                .add_filter(tipo, extensoes)
                .add_filter("Todos", &["*"])
                .pick_file() {
                *valor = caminho.to_string_lossy().into_owned();
                escolhido = Some(caminho);
            }
        }
    });
    escolhido
}

fn campo_texto(ui: &mut egui::Ui, rotulo: &str, valor: &mut String, dica: &str) {
    ui.horizontal(|ui| {
        ui.label(rotulo);
        ui.add(egui::TextEdit::singleline(valor).hint_text(dica).desired_width(480.0));
    });
}

// Argumentos no formato --opção=valor, para um texto que comece com "-" não virar opção.
fn opcional(args: &mut Vec<String>, opcao: &str, valor: &str) {
    if !valor.trim().is_empty() {
        args.push(format!("{opcao}={}", valor.trim()));
    }
}

impl App {
    fn argumentos(&self) -> Vec<String> {
        let mut args = Vec::new();
        match self.aba {
            Aba::Gerar => {
                args.push(if self.referencia.is_empty() { "REFERENCIA".into() }
                          else { self.referencia.clone() });
                args.push(format!("--estilo={}", self.estilo));
                if self.instrumental {
                    args.push("--instrumental".into());
                } else {
                    args.push(format!("--letra={}", self.letra));
                }
                args.push(format!("--versoes={}", self.versoes));
                if self.duracao > 0 { args.push(format!("--duracao={}", self.duracao)); }
                if self.bpm > 0 { args.push(format!("--bpm={}", self.bpm)); }
                opcional(&mut args, "--tom", &self.tom);
                if self.xl { args.push("--modelo=xl".into()); }
                if !self.saida.trim().is_empty() {
                    args.extend(["-o".into(), self.saida.trim().into()]);
                }
            }
            Aba::Refazer => {
                args.push("refazer".into());
                args.push(if self.r_arquivo.is_empty() { "ARQUIVO.wav".into() }
                          else { self.r_arquivo.clone() });
                args.push(format!("--de={}", self.r_de));
                args.push(format!("--ate={}", self.r_ate));
                opcional(&mut args, "--estilo", &self.r_estilo);
                opcional(&mut args, "--letra", &self.r_letra);
            }
            Aba::Extrair => {
                args.push("extrair".into());
                args.push(if self.e_video.is_empty() { "VIDEO.mp4".into() }
                          else { self.e_video.clone() });
                args.push(format!("--formato={}", self.e_formato));
                opcional(&mut args, "--saida", &self.e_saida);
            }
        }
        if self.aba != Aba::Extrair {
            opcional(&mut args, "--semente", &self.semente);
            opcional(&mut args, "--idioma", &self.idioma);
        }
        args
    }

    fn falta(&self) -> Option<&'static str> {
        match self.aba {
            Aba::Gerar if self.referencia.is_empty() => Some("escolha a referência"),
            Aba::Gerar if self.estilo.trim().is_empty() => Some("escreva o estilo"),
            Aba::Gerar if !self.instrumental && self.letra.is_empty() =>
                Some("escolha o arquivo da letra"),
            Aba::Refazer if self.r_arquivo.is_empty() => Some("escolha o WAV"),
            Aba::Refazer if self.r_de >= self.r_ate => Some("o início deve vir antes do fim"),
            Aba::Extrair if self.e_video.is_empty() => Some("escolha o vídeo"),
            _ => None,
        }
    }

    fn rodar(&mut self, ctx: &egui::Context) {
        let args = self.argumentos();
        let (tx, rx) = channel();
        self.rx = Some(rx);
        self.log = format!("$ criar_musica.py {}\n",
                           args.iter().map(|a| entre_aspas(a)).collect::<Vec<_>>().join(" "));
        let mut filho = match Command::new("python3").arg(SCRIPT).args(&args)
            .env("PYTHONUNBUFFERED", "1")
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn() {
            Ok(f) => f,
            Err(e) => {
                self.log.push_str(&format!("Erro ao iniciar python3: {e}\n"));
                return;
            }
        };
        self.pid = filho.id();
        let h1 = repassar(filho.stdout.take().unwrap(), tx.clone(), ctx.clone());
        let h2 = repassar(filho.stderr.take().unwrap(), tx.clone(), ctx.clone());
        let ctx = ctx.clone();
        self.processo = Some(thread::spawn(move || {
            let _ = h1.join();
            let _ = h2.join();
            let ok = matches!(filho.wait(), Ok(s) if s.success());
            let _ = tx.send(Msg::Concluido(if ok { "concluído" } else { "falhou" }.into()));
            ctx.request_repaint();
        }));
    }

    // O script trata SIGTERM como Ctrl+C: derruba a API e libera a GPU antes de sair.
    // SIGINT não serve, porque chega ignorado se a janela foi aberta em segundo plano.
    fn interromper(&self) {
        if self.processo.as_ref().is_some_and(|p| !p.is_finished()) {
            let _ = Command::new("kill").args(["-TERM", &self.pid.to_string()]).status();
        }
    }

    fn drenar(&mut self) {
        let Some(rx) = &self.rx else { return };
        while let Ok(msg) = rx.try_recv() {
            match msg {
                Msg::Log(linha) => { self.log.push_str(&linha); self.log.push('\n'); }
                Msg::Concluido(texto) => {
                    self.log.push_str(&format!("\n[{texto}]\n"));
                    self.processo = None;
                    if texto == "concluído" && !self.referencia.is_empty() {
                        self.saida = pasta_livre(Path::new(&self.referencia));
                    }
                }
            }
        }
    }

    fn painel_gerar(&mut self, ui: &mut egui::Ui) {
        ui.heading("Gerar música");
        let audios = ["wav", "mp3", "flac", "ogg", "m4a", "opus", "mp4", "mkv", "mov", "webm"];
        campo_arquivo(ui, "Referência:", &mut self.referencia, "Áudio e vídeo", &audios);
        campo_texto(ui, "Estilo:", &mut self.estilo, "pagode, cavaquinho, voz masculina");
        ui.checkbox(&mut self.instrumental, "Instrumental (sem voz)");
        ui.add_enabled_ui(!self.instrumental, |ui| {
            campo_arquivo(ui, "Letra:", &mut self.letra, "Texto", &["txt"]);
        });
        ui.horizontal(|ui| {
            ui.label("Versões:");
            ui.add(egui::Slider::new(&mut self.versoes, 1..=8));
            ui.label("Modelo:");
            ui.radio_value(&mut self.xl, false, "turbo");
            ui.radio_value(&mut self.xl, true, "xl");
        });
        ui.horizontal(|ui| {
            ui.label("Duração em s (0 = a da referência):");
            ui.add(egui::DragValue::new(&mut self.duracao).range(0..=600));
            ui.label("BPM (0 = medir):");
            ui.add(egui::DragValue::new(&mut self.bpm).range(0..=300));
        });
        campo_texto(ui, "Tom:", &mut self.tom, "vazio = estimar; ex.: F# minor");
        campo_texto(ui, "Pasta de saída:", &mut self.saida, "vazio = musica/saida/<nome>");
    }

    fn painel_refazer(&mut self, ui: &mut egui::Ui) {
        ui.heading("Refazer trecho");
        campo_arquivo(ui, "WAV gerado:", &mut self.r_arquivo, "WAV", &["wav"]);
        ui.horizontal(|ui| {
            ui.label("De (s):");
            ui.add(egui::DragValue::new(&mut self.r_de).range(0.0..=600.0));
            ui.label("Até (s):");
            ui.add(egui::DragValue::new(&mut self.r_ate).range(0.0..=600.0));
        });
        campo_texto(ui, "Estilo:", &mut self.r_estilo, "vazio = o da geração original");
        campo_arquivo(ui, "Letra (opcional):", &mut self.r_letra, "Texto", &["txt"]);
    }

    fn painel_extrair(&mut self, ui: &mut egui::Ui) {
        ui.heading("Extrair áudio de vídeo");
        let videos = ["mp4", "mkv", "mov", "webm", "avi"];
        campo_arquivo(ui, "Vídeo:", &mut self.e_video, "Vídeo", &videos);
        ui.horizontal(|ui| {
            ui.label("Formato:");
            ui.radio_value(&mut self.e_formato, "wav".into(), "wav");
            ui.radio_value(&mut self.e_formato, "mp3".into(), "mp3");
            ui.radio_value(&mut self.e_formato, "flac".into(), "flac");
        });
        campo_texto(ui, "Arquivo de saída:", &mut self.e_saida,
                    "vazio = ao lado do vídeo");
    }
}

impl eframe::App for App {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.drenar();
        egui::TopBottomPanel::top("menu").show(ctx, |ui| {
            egui::menu::bar(ui, |ui| {
                ui.menu_button("Músicas", |ui| {
                    if ui.button("Gerar música").clicked() { self.aba = Aba::Gerar; ui.close_menu(); }
                    if ui.button("Refazer trecho").clicked() { self.aba = Aba::Refazer; ui.close_menu(); }
                    if ui.button("Extrair áudio de vídeo").clicked() { self.aba = Aba::Extrair; ui.close_menu(); }
                });
                ui.menu_button("Serviço", |ui| {
                    if ui.button("Cantarole algo, Mestre Netto?").clicked() {
                        self.mostrar_servico = true;
                        ui.close_menu();
                    }
                });
            });
        });

        if self.mostrar_servico {
            egui::Window::new("Mordomia").collapsible(false).resizable(false).show(ctx, |ui| {
                ui.label("Senhor, deixo o canto para a placa de vídeo: ela desafina menos \
                          do que eu.\n\n— A.");
                if ui.button("Fechar").clicked() {
                    self.mostrar_servico = false;
                }
            });
        }

        egui::CentralPanel::default().show(ctx, |ui| {
            let antes = self.referencia.clone();
            match self.aba {
                Aba::Gerar => self.painel_gerar(ui),
                Aba::Refazer => self.painel_refazer(ui),
                Aba::Extrair => self.painel_extrair(ui),
            }
            if self.referencia != antes {
                self.saida = if Path::new(&self.referencia).is_file() {
                    pasta_livre(Path::new(&self.referencia))
                } else {
                    String::new()
                };
            }
            if self.aba != Aba::Extrair {
                campo_texto(ui, "Semente:", &mut self.semente, "vazio = sortear");
                campo_texto(ui, "Idioma da letra:", &mut self.idioma, "pt");
            }

            let comando: Vec<String> = self.argumentos().iter().map(|a| entre_aspas(a)).collect();
            ui.add_space(6.0);
            ui.add(egui::Label::new(
                egui::RichText::new(format!("$ criar_musica.py {}", comando.join(" ")))
                    .monospace().color(egui::Color32::from_rgb(0, 200, 0))
                    .background_color(egui::Color32::BLACK)).wrap());

            let ocupado = self.processo.is_some();
            let falta = self.falta();
            ui.horizontal(|ui| {
                let rotulo = match self.aba {
                    Aba::Gerar => "Gerar",
                    Aba::Refazer => "Refazer",
                    Aba::Extrair => "Extrair",
                };
                if ui.add_enabled(!ocupado && falta.is_none(), egui::Button::new(rotulo)).clicked() {
                    self.rodar(ctx);
                }
                if ui.add_enabled(ocupado, egui::Button::new("Cancelar")).clicked() {
                    self.interromper();
                }
                if ocupado {
                    ui.spinner();
                } else if let Some(texto) = falta {
                    ui.label(format!("Falta: {texto}."));
                }
            });

            ui.add_space(6.0);
            egui::ScrollArea::vertical().stick_to_bottom(true).auto_shrink(false).show(ui, |ui| {
                ui.add(egui::TextEdit::multiline(&mut self.log.clone())
                    .desired_rows(12)
                    .font(egui::TextStyle::Monospace).desired_width(f32::INFINITY));
            });
        });
    }

    // Fechar a janela no meio de uma geração: interrompe e espera o script limpar,
    // senão a API ficaria no ar segurando a GPU.
    fn on_exit(&mut self, _gl: Option<&eframe::glow::Context>) {
        self.interromper();
        if let Some(processo) = self.processo.take() {
            let _ = processo.join();
        }
    }
}

fn main() -> eframe::Result<()> {
    let opcoes = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default().with_inner_size([860.0, 720.0]),
        ..Default::default()
    };
    eframe::run_native("Criar música", opcoes, Box::new(|_cc| Ok(Box::new(App::default()))))
}
