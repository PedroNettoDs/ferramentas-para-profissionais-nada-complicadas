// Conversor com GUI (egui/eframe): menu bar troca entre painéis de conversão.
// Vídeo -> GIF chama o binário `ffmpeg` do sistema. WEBP -> PNG/JPEG/GIF usa
// a crate `image` (sem depender de ffmpeg para isso). As crates em si são
// baixadas e compiladas pelo cargo no primeiro `cargo build`/`cargo run`.
use eframe::egui;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc::{channel, Receiver, Sender};
use std::thread;

fn formatar_tamanho(n: u64) -> String {
    let mut n = n as f64;
    for unidade in ["B", "KB", "MB", "GB"] {
        if n < 1024.0 || unidade == "GB" {
            return if unidade == "B" {
                format!("{n:.0} {unidade}")
            } else {
                format!("{n:.1} {unidade}").replace('.', ",")
            };
        }
        n /= 1024.0;
    }
    unreachable!()
}

fn ffmpeg_presente() -> bool {
    Command::new("ffmpeg")
        .arg("-version")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .is_ok()
}

enum Msg {
    Log(String),
    Estimativa(String),
    Concluido(String),
}

// ------------------------------------------------------------------ Vídeo → GIF

fn comando_video(entrada: &str, saida: &str, fps: i32, largura: i32, inicio: f32,
                  duracao: f32, sem_loop: bool) -> Vec<String> {
    let escala = if largura > 0 { format!(",scale={largura}:-1:flags=lanczos") } else { String::new() };
    let filtro = format!(
        "fps={fps}{escala},split[a][b];[a]palettegen=stats_mode=diff[p];\
         [b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle");
    let mut args = vec!["-y".into(), "-hide_banner".into(), "-loglevel".into(), "error".into(),
                         "-stats".into()];
    if inicio > 0.0 {
        args.push("-ss".into());
        args.push(format!("{inicio:.3}"));
    }
    if duracao > 0.0 {
        args.push("-t".into());
        args.push(format!("{duracao:.3}"));
    }
    args.push("-i".into());
    args.push(entrada.to_string());
    args.push("-an".into());
    args.push("-vf".into());
    args.push(filtro);
    args.push("-loop".into());
    args.push(if sem_loop { "-1".into() } else { "0".into() });
    args.push(saida.to_string());
    args
}

fn rodar_video_conversao(entrada: String, saida: String, fps: i32, largura: i32, inicio: f32,
                         duracao: f32, sem_loop: bool, tx: Sender<Msg>, ctx: egui::Context) {
    thread::spawn(move || {
        let args = comando_video(&entrada, &saida, fps, largura, inicio, duracao, sem_loop);
        let _ = tx.send(Msg::Log(format!("$ ffmpeg {}", args.join(" "))));
        ctx.request_repaint();

        let mut child = match Command::new("ffmpeg").args(&args)
            .stdout(Stdio::piped()).stderr(Stdio::piped()).spawn() {
            Ok(c) => c,
            Err(e) => {
                let _ = tx.send(Msg::Log(format!("Erro ao iniciar ffmpeg: {e}")));
                let _ = tx.send(Msg::Concluido("falhou".into()));
                ctx.request_repaint();
                return;
            }
        };
        let stdout = child.stdout.take().unwrap();
        let stderr = child.stderr.take().unwrap();
        let (tx1, ctx1) = (tx.clone(), ctx.clone());
        let h1 = thread::spawn(move || {
            for linha in BufReader::new(stdout).lines().flatten() {
                let _ = tx1.send(Msg::Log(linha));
                ctx1.request_repaint();
            }
        });
        let (tx2, ctx2) = (tx.clone(), ctx.clone());
        let h2 = thread::spawn(move || {
            for linha in BufReader::new(stderr).lines().flatten() {
                let _ = tx2.send(Msg::Log(linha));
                ctx2.request_repaint();
            }
        });
        let status = child.wait();
        let _ = h1.join();
        let _ = h2.join();
        let ok = matches!(status, Ok(s) if s.success());
        let resultado = if ok {
            let tamanho = std::fs::metadata(&saida).map(|m| m.len()).unwrap_or(0);
            format!("concluído ({})", formatar_tamanho(tamanho))
        } else {
            "falhou".into()
        };
        let _ = tx.send(Msg::Concluido(resultado));
        ctx.request_repaint();
    });
}

fn rodar_video_estimativa(entrada: String, fps: i32, largura: i32, inicio: f32,
                          duracao_pedida: f32, tx: Sender<Msg>, ctx: egui::Context) {
    thread::spawn(move || {
        let saida_ffprobe = Command::new("ffprobe")
            .args(["-v", "error", "-show_entries", "format=duration",
                   "-of", "default=noprint_wrappers=1:nokey=1", &entrada])
            .output();
        let total: f32 = match saida_ffprobe {
            Ok(o) => String::from_utf8_lossy(&o.stdout).trim().parse().unwrap_or(0.0),
            Err(_) => 0.0,
        };
        let duracao_real = if duracao_pedida > 0.0 { duracao_pedida } else { (total - inicio).max(0.0) };
        let amostra = duracao_real.min(2.0);
        if amostra <= 0.0 {
            let _ = tx.send(Msg::Estimativa("Trecho inválido".into()));
            ctx.request_repaint();
            return;
        }
        let escala = if largura > 0 { format!(",scale={largura}:-1:flags=lanczos") } else { String::new() };
        let filtro = format!(
            "fps={fps}{escala},split[a][b];[a]palettegen=stats_mode=diff[p];\
             [b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle");
        let saida = Command::new("ffmpeg")
            .args(["-v", "error", "-ss", &format!("{inicio:.3}"), "-t", &format!("{amostra:.3}"),
                   "-i", &entrada, "-vf", &filtro, "-loop", "0", "-f", "gif", "pipe:1"])
            .output();
        let texto = match saida {
            Ok(o) if o.status.success() && !o.stdout.is_empty() => {
                let estimado = (o.stdout.len() as f32 * duracao_real / amostra) as u64;
                format!("Tamanho previsto: ≈ {} (trecho de {:.1}s)", formatar_tamanho(estimado), duracao_real)
            }
            _ => "Não foi possível estimar".into(),
        };
        let _ = tx.send(Msg::Estimativa(texto));
        ctx.request_repaint();
    });
}

// ------------------------------------------------------------------ WEBP → Imagem

#[derive(Clone, Copy, PartialEq)]
enum Formato { Png, Jpeg, Gif }

impl Formato {
    fn extensao(self) -> &'static str {
        match self {
            Formato::Png => "png",
            Formato::Jpeg => "jpg",
            Formato::Gif => "gif",
        }
    }
    fn rotulo(self) -> &'static str {
        match self {
            Formato::Png => "PNG",
            Formato::Jpeg => "JPEG",
            Formato::Gif => "GIF (animado)",
        }
    }
}

fn converter_webp(entrada: &Path, saida: &Path) -> Result<(), String> {
    use image::codecs::gif::GifEncoder;
    use image::codecs::webp::WebPDecoder;
    use image::AnimationDecoder;
    use std::fs::File;

    let arquivo = File::open(entrada).map_err(|e| e.to_string())?;
    let decodificador = WebPDecoder::new(std::io::BufReader::new(arquivo)).map_err(|e| e.to_string())?;
    let quadros = decodificador.into_frames().collect_frames().map_err(|e| e.to_string())?;
    if quadros.is_empty() {
        return Err("arquivo sem quadros de imagem".into());
    }

    let extensao = saida.extension().and_then(|s| s.to_str()).unwrap_or("png").to_lowercase();
    match extensao.as_str() {
        "gif" => {
            let destino = File::create(saida).map_err(|e| e.to_string())?;
            let mut encoder = GifEncoder::new(std::io::BufWriter::new(destino));
            encoder.encode_frames(quadros.into_iter()).map_err(|e| e.to_string())?;
        }
        "jpg" | "jpeg" => {
            let buffer = quadros[0].buffer();
            let (largura, altura) = buffer.dimensions();
            let mut rgb = image::RgbImage::new(largura, altura);
            for (x, y, pixel) in buffer.enumerate_pixels() {
                let [r, g, b, a] = pixel.0;
                let af = a as f32 / 255.0;
                let fundir = |c: u8| ((c as f32) * af + 255.0 * (1.0 - af)) as u8;
                rgb.put_pixel(x, y, image::Rgb([fundir(r), fundir(g), fundir(b)]));
            }
            rgb.save(saida).map_err(|e| e.to_string())?;
        }
        _ => {
            quadros[0].buffer().save(saida).map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

fn rodar_webp(entrada: String, saida: String, apenas_estimar: bool,
              tx: Sender<Msg>, ctx: egui::Context) {
    thread::spawn(move || {
        let destino = if apenas_estimar {
            let ext = Path::new(&saida).extension().and_then(|s| s.to_str()).unwrap_or("png");
            let mut p = std::env::temp_dir();
            p.push(format!("conversor_estimativa_tmp.{ext}"));
            p
        } else {
            PathBuf::from(&saida)
        };
        match converter_webp(Path::new(&entrada), &destino) {
            Ok(()) => {
                let tamanho = std::fs::metadata(&destino).map(|m| m.len()).unwrap_or(0);
                if apenas_estimar {
                    let _ = std::fs::remove_file(&destino);
                    let _ = tx.send(Msg::Estimativa(
                        format!("Tamanho previsto: {} (exato)", formatar_tamanho(tamanho))));
                } else {
                    let _ = tx.send(Msg::Concluido(format!("concluído ({})", formatar_tamanho(tamanho))));
                }
            }
            Err(e) => {
                if apenas_estimar {
                    let _ = tx.send(Msg::Estimativa(format!("Não foi possível estimar: {e}")));
                } else {
                    let _ = tx.send(Msg::Log(format!("Falha ao converter: {e}")));
                    let _ = tx.send(Msg::Concluido("falhou".into()));
                }
            }
        }
        ctx.request_repaint();
    });
}

// ------------------------------------------------------------------------ App

#[derive(PartialEq, Clone, Copy)]
enum Aba { Video, Webp }

struct App {
    aba: Aba,
    ffmpeg_ok: bool,
    mostrar_servico: bool,

    v_entrada: String,
    v_saida: String,
    v_fps: i32,
    v_largura: i32,
    v_inicio: f32,
    v_duracao: f32,
    v_sem_loop: bool,
    v_log: String,
    v_estimativa: String,
    v_ocupado: bool,
    v_rx: Option<Receiver<Msg>>,

    w_entrada: String,
    w_formato: Formato,
    w_saida: String,
    w_log: String,
    w_estimativa: String,
    w_ocupado: bool,
    w_rx: Option<Receiver<Msg>>,
}

impl Default for App {
    fn default() -> Self {
        Self {
            aba: Aba::Video,
            ffmpeg_ok: ffmpeg_presente(),
            mostrar_servico: false,
            v_entrada: String::new(),
            v_saida: String::new(),
            v_fps: 15,
            v_largura: 720,
            v_inicio: 0.0,
            v_duracao: 0.0,
            v_sem_loop: false,
            v_log: String::new(),
            v_estimativa: "Tamanho previsto: —".into(),
            v_ocupado: false,
            v_rx: None,
            w_entrada: String::new(),
            w_formato: Formato::Png,
            w_saida: String::new(),
            w_log: String::new(),
            w_estimativa: "Tamanho previsto: —".into(),
            w_ocupado: false,
            w_rx: None,
        }
    }
}

impl App {
    fn drenar(rx: &Option<Receiver<Msg>>, log: &mut String, estimativa: &mut String, ocupado: &mut bool) {
        if let Some(rx) = rx {
            while let Ok(msg) = rx.try_recv() {
                match msg {
                    Msg::Log(linha) => { log.push_str(&linha); log.push('\n'); }
                    Msg::Estimativa(texto) => *estimativa = texto,
                    Msg::Concluido(texto) => {
                        log.push_str(&format!("\n[{texto}]\n"));
                        *ocupado = false;
                    }
                }
            }
        }
    }

    fn painel_video(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        Self::drenar(&self.v_rx, &mut self.v_log, &mut self.v_estimativa, &mut self.v_ocupado);

        ui.heading("Vídeo → GIF");
        if !self.ffmpeg_ok {
            let dica = if cfg!(target_os = "macos") { "brew install ffmpeg" } else { "sudo apt install ffmpeg" };
            ui.colored_label(egui::Color32::RED, format!("ffmpeg não encontrado. Rode: {dica}"));
        }
        ui.horizontal(|ui| {
            ui.label("Vídeo de entrada:");
            ui.text_edit_singleline(&mut self.v_entrada);
            if ui.button("Procurar…").clicked() {
                if let Some(caminho) = rfd::FileDialog::new()
                    .add_filter("Vídeos", &["mp4", "mkv", "mov", "webm", "avi", "m4v"])
                    .pick_file() {
                    self.v_entrada = caminho.to_string_lossy().into_owned();
                    if self.v_saida.is_empty() {
                        self.v_saida = caminho.with_extension("gif").to_string_lossy().into_owned();
                    }
                }
            }
        });
        ui.horizontal(|ui| {
            ui.label("GIF de saída:");
            ui.text_edit_singleline(&mut self.v_saida);
            if ui.button("Salvar como…").clicked() {
                if let Some(caminho) = rfd::FileDialog::new().add_filter("GIF", &["gif"]).save_file() {
                    self.v_saida = caminho.to_string_lossy().into_owned();
                }
            }
        });
        ui.horizontal(|ui| {
            ui.label("FPS:");
            ui.add(egui::Slider::new(&mut self.v_fps, 1..=60));
            ui.label("Largura (0 = original):");
            ui.add(egui::DragValue::new(&mut self.v_largura).range(0..=4096));
        });
        ui.horizontal(|ui| {
            ui.label("Início (s):");
            ui.add(egui::DragValue::new(&mut self.v_inicio).range(0.0..=100000.0));
            ui.label("Duração (0 = até o fim):");
            ui.add(egui::DragValue::new(&mut self.v_duracao).range(0.0..=100000.0));
        });
        ui.checkbox(&mut self.v_sem_loop, "Tocar só uma vez (sem loop)");

        let args = comando_video(&self.v_entrada, &self.v_saida, self.v_fps, self.v_largura,
                                 self.v_inicio, self.v_duracao, self.v_sem_loop);
        ui.add_space(6.0);
        ui.monospace(egui::RichText::new(format!("$ ffmpeg {}", args.join(" ")))
            .color(egui::Color32::from_rgb(0, 200, 0)).background_color(egui::Color32::BLACK));

        ui.horizontal(|ui| {
            if ui.add_enabled(!self.v_ocupado && self.ffmpeg_ok, egui::Button::new("Prever tamanho")).clicked() {
                self.v_estimativa = "calculando…".into();
                let (tx, rx) = channel();
                self.v_rx = Some(rx);
                rodar_video_estimativa(self.v_entrada.clone(), self.v_fps, self.v_largura,
                                       self.v_inicio, self.v_duracao, tx, ctx.clone());
            }
            if ui.add_enabled(!self.v_ocupado && self.ffmpeg_ok, egui::Button::new("Converter")).clicked() {
                self.v_ocupado = true;
                self.v_log.clear();
                let (tx, rx) = channel();
                self.v_rx = Some(rx);
                rodar_video_conversao(self.v_entrada.clone(), self.v_saida.clone(), self.v_fps,
                                      self.v_largura, self.v_inicio, self.v_duracao, self.v_sem_loop,
                                      tx, ctx.clone());
            }
            ui.label(&self.v_estimativa);
        });

        ui.add_space(6.0);
        egui::ScrollArea::vertical().max_height(260.0).show(ui, |ui| {
            ui.add(egui::TextEdit::multiline(&mut self.v_log.clone())
                .font(egui::TextStyle::Monospace).desired_width(f32::INFINITY));
        });
    }

    fn painel_webp(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        Self::drenar(&self.w_rx, &mut self.w_log, &mut self.w_estimativa, &mut self.w_ocupado);

        ui.heading("WEBP → Imagem");
        ui.horizontal(|ui| {
            ui.label("WEBP de entrada:");
            ui.text_edit_singleline(&mut self.w_entrada);
            if ui.button("Procurar…").clicked() {
                if let Some(caminho) = rfd::FileDialog::new().add_filter("WEBP", &["webp"]).pick_file() {
                    self.w_entrada = caminho.to_string_lossy().into_owned();
                    self.w_saida = caminho.with_extension(self.w_formato.extensao())
                        .to_string_lossy().into_owned();
                }
            }
        });
        ui.horizontal(|ui| {
            ui.label("Formato de saída:");
            for formato in [Formato::Png, Formato::Jpeg, Formato::Gif] {
                if ui.radio_value(&mut self.w_formato, formato, formato.rotulo()).clicked()
                    && !self.w_entrada.is_empty() {
                    self.w_saida = Path::new(&self.w_entrada).with_extension(formato.extensao())
                        .to_string_lossy().into_owned();
                }
            }
        });
        ui.horizontal(|ui| {
            ui.label("Arquivo de saída:");
            ui.text_edit_singleline(&mut self.w_saida);
            if ui.button("Salvar como…").clicked() {
                if let Some(caminho) = rfd::FileDialog::new().save_file() {
                    self.w_saida = caminho.to_string_lossy().into_owned();
                }
            }
        });

        ui.add_space(6.0);
        ui.monospace(egui::RichText::new(
            format!("$ webp→{}  entrada={}  saída={}", self.w_formato.extensao(),
                   if self.w_entrada.is_empty() { "ARQUIVO.webp" } else { &self.w_entrada },
                   if self.w_saida.is_empty() { "—" } else { &self.w_saida }))
            .color(egui::Color32::from_rgb(0, 200, 0)).background_color(egui::Color32::BLACK));

        ui.horizontal(|ui| {
            if ui.add_enabled(!self.w_ocupado, egui::Button::new("Prever tamanho")).clicked() {
                self.w_estimativa = "calculando…".into();
                let (tx, rx) = channel();
                self.w_rx = Some(rx);
                rodar_webp(self.w_entrada.clone(), self.w_saida.clone(), true, tx, ctx.clone());
            }
            if ui.add_enabled(!self.w_ocupado, egui::Button::new("Converter")).clicked() {
                self.w_ocupado = true;
                self.w_log.clear();
                let (tx, rx) = channel();
                self.w_rx = Some(rx);
                rodar_webp(self.w_entrada.clone(), self.w_saida.clone(), false, tx, ctx.clone());
            }
            ui.label(&self.w_estimativa);
        });

        ui.add_space(6.0);
        egui::ScrollArea::vertical().max_height(260.0).show(ui, |ui| {
            ui.add(egui::TextEdit::multiline(&mut self.w_log.clone())
                .font(egui::TextStyle::Monospace).desired_width(f32::INFINITY));
        });
    }
}

impl eframe::App for App {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        egui::TopBottomPanel::top("menu").show(ctx, |ui| {
            egui::menu::bar(ui, |ui| {
                ui.menu_button("Conversões", |ui| {
                    if ui.button("Vídeo → GIF").clicked() { self.aba = Aba::Video; ui.close_menu(); }
                    if ui.button("WEBP → Imagem").clicked() { self.aba = Aba::Webp; ui.close_menu(); }
                });
                ui.menu_button("Serviço", |ui| {
                    if ui.button("Trazer o café, Mestre Netto?").clicked() {
                        self.mostrar_servico = true;
                        ui.close_menu();
                    }
                });
            });
        });

        if self.mostrar_servico {
            egui::Window::new("Mordomia").collapsible(false).resizable(false).show(ctx, |ui| {
                ui.label(
                    "Infelizmente, senhor, meus talentos se limitam a paletas de GIF e \
                     conversão de imagens — o café continua sendo trabalho seu.\n\n— A.");
                if ui.button("Fechar").clicked() {
                    self.mostrar_servico = false;
                }
            });
        }

        egui::CentralPanel::default().show(ctx, |ui| {
            match self.aba {
                Aba::Video => self.painel_video(ui, ctx),
                Aba::Webp => self.painel_webp(ui, ctx),
            }
        });
    }
}

fn main() -> eframe::Result<()> {
    let opcoes = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default().with_inner_size([860.0, 660.0]),
        ..Default::default()
    };
    eframe::run_native("Conversor", opcoes, Box::new(|_cc| Ok(Box::new(App::default()))))
}
