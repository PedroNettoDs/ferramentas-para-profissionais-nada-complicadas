// Janela comum das ferramentas de linha de comando: cada binário em src/bin só
// descreve os campos de cada script; aqui ficam o menu, o formulário, a prévia
// do comando e o console. O script roda num pseudoterminal, então as perguntas
// que ele faz (e a senha do sudo) são respondidas na linha de entrada.
//
// Lista com botões: uma linha de saída `@item<TAB>texto<TAB>Botão<TAB>arg␟arg<TAB>Botão…`
// (args separados por \x1f) vira uma linha da lista, e cada botão roda o
// mesmo script com aqueles argumentos.
use eframe::egui;
use std::io::{Read, Write};
use std::path::Path;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{channel, Receiver, Sender};
use std::thread;
use std::time::{Duration, Instant};

const RAIZ: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/..");

// pty.spawn dá um terminal de verdade ao script. SIGINT volta ao normal porque
// chega ignorado quando a janela é aberta em segundo plano.
const PSEUDOTERMINAL: &str = "import os, pty, signal, sys
signal.signal(signal.SIGINT, signal.SIG_DFL)
sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))";

pub enum Tipo {
    Texto,
    Arquivo,
    Pasta,
    Salvar,
    /// Vários arquivos ou pastas, um por linha.
    Varios,
    /// A primeira é a inicial; vazia significa não mandar a opção.
    Escolha(&'static [&'static str]),
    Marca,
}

pub struct Campo {
    pub rotulo: &'static str,
    /// Vazio = argumento posicional.
    pub opcao: &'static str,
    pub tipo: Tipo,
    pub dica: &'static str,
    pub obrigatorio: bool,
    /// Valor guardado entre aberturas da janela e repetido nos campos de mesmo rótulo.
    pub lembrar: bool,
}

pub fn campo(rotulo: &'static str, opcao: &'static str, tipo: Tipo, dica: &'static str) -> Campo {
    Campo { rotulo, opcao, tipo, dica, obrigatorio: false, lembrar: false }
}

pub fn lembrado(rotulo: &'static str, opcao: &'static str, tipo: Tipo, dica: &'static str) -> Campo {
    Campo { rotulo, opcao, tipo, dica, obrigatorio: false, lembrar: true }
}

pub fn obrigatorio(rotulo: &'static str, opcao: &'static str, tipo: Tipo, dica: &'static str) -> Campo {
    Campo { rotulo, opcao, tipo, dica, obrigatorio: true, lembrar: false }
}

pub struct Ferramenta {
    pub nome: &'static str,
    pub descricao: &'static str,
    pub programa: &'static str,
    /// Caminho a partir da raiz do repositório.
    pub script: &'static str,
    pub campos: Vec<Campo>,
}

struct Execucao {
    filho: thread::JoinHandle<()>,
    pid: u32,
    entrada: ChildStdin,
    rx: Receiver<Vec<u8>>,
    fim: Receiver<bool>,
    cancelado: bool,
}

struct App {
    ferramentas: Vec<Ferramenta>,
    valores: Vec<Vec<String>>,
    atual: usize,
    log: String,
    resto: Vec<u8>,
    volta_linha: bool,
    resposta: String,
    execucao: Option<Execucao>,
    /// Arquivo dos campos lembrados: uma linha `rótulo=valor` cada.
    memoria: std::path::PathBuf,
    lembrados: std::collections::BTreeMap<String, String>,
    itens: Vec<Item>,
}

struct Item {
    texto: String,
    acoes: Vec<(String, Vec<String>)>,
}

fn ler_item(linha: &str) -> Option<Item> {
    let mut partes = linha.strip_prefix("@item\t")?.split('\t');
    let texto = partes.next()?.to_string();
    let mut acoes = Vec::new();
    while let (Some(rotulo), Some(args)) = (partes.next(), partes.next()) {
        acoes.push((rotulo.to_string(), args.split('\x1f').map(String::from).collect()));
    }
    Some(Item { texto, acoes })
}

fn entre_aspas(arg: &str) -> String {
    if !arg.is_empty() && arg.chars().all(|c| c.is_alphanumeric() || "-_./=@:".contains(c)) {
        arg.to_string()
    } else {
        format!("'{}'", arg.replace('\'', "'\\''"))
    }
}

fn repassar(mut leitor: impl Read + Send + 'static, tx: Sender<Vec<u8>>, ctx: egui::Context)
            -> thread::JoinHandle<()> {
    thread::spawn(move || {
        let mut bloco = [0u8; 4096];
        while let Ok(n) = leitor.read(&mut bloco) {
            if n == 0 || tx.send(bloco[..n].to_vec()).is_err() {
                break;
            }
            ctx.request_repaint();
        }
    })
}

impl App {
    fn argumentos(&self) -> Vec<String> {
        let mut args = Vec::new();
        for (campo, valor) in self.ferramentas[self.atual].campos.iter().zip(&self.valores[self.atual]) {
            let valor = valor.trim();
            if valor.is_empty() {
                continue;
            }
            match campo.tipo {
                Tipo::Marca => args.push(campo.opcao.to_string()),
                Tipo::Varios => args.extend(valor.lines().map(str::trim)
                    .filter(|l| !l.is_empty()).map(String::from)),
                _ if campo.opcao.is_empty() => args.push(valor.to_string()),
                _ if campo.opcao.starts_with("--") => args.push(format!("{}={valor}", campo.opcao)),
                _ => args.extend([campo.opcao.to_string(), valor.to_string()]),
            }
        }
        args
    }

    fn comando(&self) -> String {
        let f = &self.ferramentas[self.atual];
        let mut partes = vec![f.programa.to_string(), f.script.to_string()];
        partes.extend(self.argumentos().iter().map(|a| entre_aspas(a)));
        format!("$ {}", partes.join(" "))
    }

    fn falta(&self) -> Option<&'static str> {
        self.ferramentas[self.atual].campos.iter().zip(&self.valores[self.atual])
            .find(|(c, v)| c.obrigatorio && v.trim().is_empty())
            .map(|(c, _)| c.rotulo)
    }

    fn rodar(&mut self, ctx: &egui::Context) {
        self.itens.clear();
        let (comando, args) = (self.comando(), self.argumentos());
        self.executar(ctx, comando, args);
    }

    /// Botão de uma linha da lista: a lista fica, a saída vai para o console.
    fn rodar_acao(&mut self, ctx: &egui::Context, args: Vec<String>) {
        let f = &self.ferramentas[self.atual];
        let mut partes = vec![f.programa.to_string(), f.script.to_string()];
        partes.extend(args.iter().map(|a| entre_aspas(a)));
        self.executar(ctx, format!("$ {}", partes.join(" ")), args);
    }

    fn executar(&mut self, ctx: &egui::Context, comando: String, args: Vec<String>) {
        let f = &self.ferramentas[self.atual];
        self.log = format!("{comando}\n");
        self.resto.clear();
        self.volta_linha = false;
        let casa = std::env::var("HOME").unwrap_or_else(|_| "/".into());
        let mut filho: Child = match Command::new("python3")
            .args(["-c", PSEUDOTERMINAL, f.programa])
            .arg(Path::new(RAIZ).join(f.script))
            .args(args)
            .current_dir(casa)
            .env("PYTHONUNBUFFERED", "1")
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn() {
            Ok(filho) => filho,
            Err(e) => {
                self.log.push_str(&format!("Erro ao iniciar: {e}\n"));
                return;
            }
        };
        let (tx, rx) = channel();
        let (tx_fim, fim) = channel();
        let pid = filho.id();
        let entrada = filho.stdin.take().unwrap();
        let h1 = repassar(filho.stdout.take().unwrap(), tx.clone(), ctx.clone());
        let h2 = repassar(filho.stderr.take().unwrap(), tx, ctx.clone());
        let ctx = ctx.clone();
        let espera = thread::spawn(move || {
            let _ = h1.join();
            let _ = h2.join();
            let _ = tx_fim.send(matches!(filho.wait(), Ok(s) if s.success()));
            ctx.request_repaint();
        });
        self.execucao = Some(Execucao { filho: espera, pid, entrada, rx, fim, cancelado: false });
    }

    fn enviar(&mut self, bytes: &[u8]) {
        if let Some(e) = &mut self.execucao {
            let _ = e.entrada.write_all(bytes);
            let _ = e.entrada.flush();
        }
    }

    // Primeiro um Ctrl+C no pseudoterminal, para o script limpar o que criou;
    // na segunda vez, mata.
    fn cancelar(&mut self) {
        let Some(e) = &mut self.execucao else { return };
        if e.cancelado {
            let _ = Command::new("kill").args(["-KILL", &e.pid.to_string()]).status();
        } else {
            e.cancelado = true;
            self.enviar(b"\x03");
        }
    }

    // Saída de terminal para texto: tira sequências ANSI e trata o \r das barras
    // de progresso, que reescreve a linha.
    fn acrescentar(&mut self, bytes: &[u8]) {
        self.resto.extend_from_slice(bytes);
        let validos = match std::str::from_utf8(&self.resto) {
            Ok(_) => self.resto.len(),
            Err(e) if e.error_len().is_none() => e.valid_up_to(),
            Err(_) => self.resto.len(),
        };
        // Sequência de escape cortada no fim do bloco: espera o resto.
        let mut corte = validos;
        if let Some(i) = self.resto[..validos].iter().rposition(|&b| b == 0x1b) {
            if validos - i < 32 && !self.resto[i + 1..validos].iter()
                .any(|b| b.is_ascii_alphabetic() || *b == 7) {
                corte = i;
            }
        }
        let texto = String::from_utf8_lossy(&self.resto[..corte]).into_owned();
        self.resto.drain(..corte);

        let mut letras = texto.chars().peekable();
        while let Some(c) = letras.next() {
            match c {
                '\x1b' => match letras.next() {
                    Some('[') => { for c in letras.by_ref() { if ('@'..='~').contains(&c) { break; } } }
                    Some(']') => { for c in letras.by_ref() { if c == '\x07' { break; } } }
                    _ => {}
                },
                '\r' => self.volta_linha = true,
                '\n' => {
                    self.volta_linha = false;
                    let inicio = self.log.rfind('\n').map_or(0, |i| i + 1);
                    if let Some(item) = ler_item(&self.log[inicio..]) {
                        self.itens.push(item);
                        self.log.truncate(inicio);
                    } else {
                        self.log.push('\n');
                    }
                }
                '\x08' => { if !self.log.ends_with('\n') { self.log.pop(); } }
                _ => {
                    if std::mem::take(&mut self.volta_linha) {
                        let inicio = self.log.rfind('\n').map_or(0, |i| i + 1);
                        self.log.truncate(inicio);
                    }
                    self.log.push(c);
                }
            }
        }
        if self.log.len() > 200_000 {
            let mut inicio = self.log.len() - 150_000;
            while !self.log.is_char_boundary(inicio) { inicio += 1; }
            self.log.drain(..inicio);
        }
    }

    fn drenar(&mut self) {
        let Some(e) = &self.execucao else { return };
        let blocos: Vec<Vec<u8>> = e.rx.try_iter().collect();
        let fim = e.fim.try_recv().ok();
        let sobra: Vec<Vec<u8>> = e.rx.try_iter().collect();
        for bloco in blocos.iter().chain(&sobra) {
            self.acrescentar(bloco);
        }
        if let Some(ok) = fim {
            self.log.push_str(if ok { "\n[concluído]\n" } else { "\n[falhou]\n" });
            self.execucao = None;
            self.resposta.clear();
        }
    }

    /// Repete nas outras ferramentas e grava no disco o que mudou nos campos lembrados.
    fn lembrar(&mut self) {
        let mut mudou = false;
        for (campo, valor) in self.ferramentas[self.atual].campos.iter().zip(&self.valores[self.atual]) {
            if campo.lembrar && self.lembrados.get(campo.rotulo) != Some(valor) {
                self.lembrados.insert(campo.rotulo.to_string(), valor.clone());
                mudou = true;
            }
        }
        if !mudou {
            return;
        }
        for (f, valores) in self.ferramentas.iter().zip(&mut self.valores) {
            for (campo, valor) in f.campos.iter().zip(valores) {
                if let Some(v) = self.lembrados.get(campo.rotulo).filter(|_| campo.lembrar) {
                    *valor = v.clone();
                }
            }
        }
        let texto: String = self.lembrados.iter()
            .map(|(k, v)| format!("{k}={}\n", v.replace('\n', " "))).collect();
        if let Some(pasta) = self.memoria.parent() {
            let _ = std::fs::create_dir_all(pasta);
        }
        let _ = std::fs::write(&self.memoria, texto);
    }

    fn formulario(&mut self, ui: &mut egui::Ui) {
        let f = &self.ferramentas[self.atual];
        ui.heading(f.nome);
        ui.label(f.descricao);
        for (campo, valor) in f.campos.iter().zip(&mut self.valores[self.atual]) {
            ui.horizontal(|ui| {
                if let Tipo::Marca = campo.tipo {
                    let mut marcado = !valor.is_empty();
                    ui.checkbox(&mut marcado, campo.rotulo);
                    *valor = if marcado { "1".into() } else { String::new() };
                    return;
                }
                ui.label(format!("{}:", campo.rotulo));
                match campo.tipo {
                    Tipo::Escolha(opcoes) => {
                        for opcao in opcoes {
                            let rotulo = if opcao.is_empty() { "padrão" } else { opcao };
                            ui.radio_value(valor, opcao.to_string(), rotulo);
                        }
                    }
                    Tipo::Varios => {
                        ui.add(egui::TextEdit::multiline(valor).hint_text(campo.dica)
                            .desired_rows(3).desired_width(480.0));
                        ui.vertical(|ui| {
                            let novos = if ui.button("Arquivos…").clicked() {
                                rfd::FileDialog::new().pick_files()
                            } else if ui.button("Pasta…").clicked() {
                                rfd::FileDialog::new().pick_folder().map(|p| vec![p])
                            } else {
                                None
                            };
                            for caminho in novos.into_iter().flatten() {
                                if !valor.is_empty() && !valor.ends_with('\n') { valor.push('\n'); }
                                valor.push_str(&caminho.to_string_lossy());
                            }
                        });
                    }
                    _ => {
                        ui.add(egui::TextEdit::singleline(valor).hint_text(campo.dica)
                            .desired_width(480.0));
                        let botao = match campo.tipo {
                            Tipo::Arquivo | Tipo::Pasta => "Procurar…",
                            Tipo::Salvar => "Salvar como…",
                            _ => return,
                        };
                        if ui.button(botao).clicked() {
                            let dialogo = rfd::FileDialog::new();
                            let escolhido = match campo.tipo {
                                Tipo::Pasta => dialogo.pick_folder(),
                                Tipo::Salvar => dialogo.save_file(),
                                _ => dialogo.pick_file(),
                            };
                            if let Some(caminho) = escolhido {
                                *valor = caminho.to_string_lossy().into_owned();
                            }
                        }
                    }
                }
            });
        }
    }
}

impl eframe::App for App {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.drenar();
        let ocupado = self.execucao.is_some();
        egui::TopBottomPanel::top("menu").show(ctx, |ui| {
            egui::menu::bar(ui, |ui| {
                ui.menu_button("Ferramentas", |ui| {
                    for (i, f) in self.ferramentas.iter().enumerate() {
                        if ui.add_enabled(!ocupado, egui::Button::new(f.nome)).clicked() {
                            if self.atual != i { self.itens.clear(); }
                            self.atual = i;
                            ui.close_menu();
                        }
                    }
                });
            });
        });

        egui::CentralPanel::default().show(ctx, |ui| {
            ui.add_enabled_ui(!ocupado, |ui| self.formulario(ui));
            self.lembrar();

            ui.add_space(6.0);
            ui.add(egui::Label::new(egui::RichText::new(self.comando())
                .monospace().color(egui::Color32::from_rgb(0, 200, 0))
                .background_color(egui::Color32::BLACK)).wrap());

            let falta = self.falta();
            ui.horizontal(|ui| {
                if ui.add_enabled(!ocupado && falta.is_none(), egui::Button::new("Rodar")).clicked() {
                    self.rodar(ctx);
                }
                if ui.add_enabled(ocupado, egui::Button::new("Cancelar")).clicked() {
                    self.cancelar();
                }
                if ocupado {
                    ui.spinner();
                } else if let Some(rotulo) = falta {
                    ui.label(format!("Falta: {rotulo}."));
                }
            });

            if ocupado {
                let ultima = self.log.lines().last().unwrap_or("").to_lowercase();
                let senha = ultima.contains("senha") || ultima.contains("password");
                ui.horizontal(|ui| {
                    ui.label("Responder:");
                    let linha = ui.add(egui::TextEdit::singleline(&mut self.resposta)
                        .password(senha).desired_width(480.0));
                    let enter = linha.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter));
                    if ui.button("Enviar").clicked() || enter {
                        let texto = format!("{}\n", std::mem::take(&mut self.resposta));
                        self.enviar(texto.as_bytes());
                        linha.request_focus();
                    }
                });
            }

            if !self.itens.is_empty() {
                ui.add_space(6.0);
                let mut clicado = None;
                egui::ScrollArea::vertical().id_source("itens").max_height(ui.available_height() * 0.6)
                    .auto_shrink([false, true]).show(ui, |ui| {
                    egui::Grid::new("grade").striped(true).show(ui, |ui| {
                        for item in &self.itens {
                            let cor = if item.texto.contains("SUSPEITO") {
                                egui::Color32::from_rgb(230, 80, 80)
                            } else if item.texto.contains("ATENÇÃO") {
                                egui::Color32::from_rgb(230, 190, 60)
                            } else {
                                ui.visuals().text_color()
                            };
                            ui.horizontal(|ui| {
                                for (rotulo, args) in &item.acoes {
                                    if ui.add_enabled(!ocupado, egui::Button::new(rotulo.as_str())).clicked() {
                                        clicado = Some(args.clone());
                                    }
                                }
                            });
                            ui.label(egui::RichText::new(&item.texto).monospace().color(cor));
                            ui.end_row();
                        }
                    });
                });
                if let Some(args) = clicado {
                    self.rodar_acao(ctx, args);
                }
            }

            ui.add_space(6.0);
            egui::ScrollArea::vertical().stick_to_bottom(true).auto_shrink(false).show(ui, |ui| {
                ui.add(egui::TextEdit::multiline(&mut self.log.as_str())
                    .font(egui::TextStyle::Monospace).desired_rows(10)
                    .desired_width(f32::INFINITY));
            });
        });
    }

    // Fechar no meio: cancela e espera o script limpar antes de sair.
    fn on_exit(&mut self, _gl: Option<&eframe::glow::Context>) {
        self.cancelar();
        let inicio = Instant::now();
        while self.execucao.as_ref().is_some_and(|e| !e.filho.is_finished()) {
            if inicio.elapsed() > Duration::from_secs(20) {
                self.cancelar();
                break;
            }
            thread::sleep(Duration::from_millis(100));
        }
    }
}

pub fn abrir(titulo: &str, ferramentas: Vec<Ferramenta>) -> eframe::Result<()> {
    let memoria = std::path::PathBuf::from(std::env::var("HOME").unwrap_or_default())
        .join(".config/interfaces").join(format!("{titulo}.txt"));
    let lembrados: std::collections::BTreeMap<String, String> = std::fs::read_to_string(&memoria)
        .unwrap_or_default().lines()
        .filter_map(|l| l.split_once('=').map(|(k, v)| (k.to_string(), v.to_string()))).collect();
    let valores = ferramentas.iter().map(|f| f.campos.iter().map(|c| match c.tipo {
        _ if c.lembrar && lembrados.contains_key(c.rotulo) => lembrados[c.rotulo].clone(),
        Tipo::Escolha(opcoes) => opcoes[0].to_string(),
        _ => String::new(),
    }).collect()).collect();
    let app = App { ferramentas, valores, atual: 0, log: String::new(), resto: Vec::new(),
                    volta_linha: false, resposta: String::new(), execucao: None,
                    memoria, lembrados, itens: Vec::new() };
    let opcoes = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default().with_inner_size([860.0, 720.0]),
        ..Default::default()
    };
    eframe::run_native(titulo, opcoes, Box::new(|_cc| Ok(Box::new(app))))
}
