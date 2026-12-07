// Strings for the popup and the tutorial page, in English and Portuguese.
// Elements with data-t get their text from here; data-h gets HTML (only our own strings).

const STRINGS = {
  en: {
    title: "AliExpress Coins",
    subtitle: "Your login in Home Assistant",
    help: "Tutorial",
    settings: "Settings",
    back: "Back",

    // Setup view
    setup_title: "Connect to Home Assistant",
    setup_1: "In Home Assistant, open the <b>AliExpress</b> panel.",
    setup_2: "Open <b>Import login from a computer</b> and tap <b>Copy</b> next to the setup code.",
    setup_3: "Paste the code below.",
    code_label: "Setup code",
    connect: "Connect",
    connecting: "Connecting…",
    setup_no_code: "No code in the panel? Follow the tutorial: the add-on's port must be turned on first.",
    open_tutorial: "Open the full tutorial",

    // Main view
    ali: "AliExpress in this browser",
    ali_ok: "Logged in",
    ali_until: "login valid until {date}",
    ali_no: "Not logged in",
    ali_login: "Log in",
    ha: "Home Assistant",
    ha_ok: "Connected",
    ha_checking: "Checking…",
    ha_no: "Can't reach it",
    send: "Send login to Home Assistant",
    sending: "Sending…",
    sent: "Login sent",
    sent_detail: "{n} cookies imported. The add-on's login is valid until {date}. Run a check-in in the panel to test it.",
    copy_hint: "No port in Home Assistant?",
    copy: "Copy login to paste in the panel",
    copied: "Copied",
    copied_detail: "Paste it in the panel, under Import login from a computer.",

    // Settings view
    settings_current: "Connected to",
    settings_change: "Paste a new setup code to change the address or token.",
    disconnect: "Disconnect",
    save: "Save",

    // Errors
    err_code: "That is not a whole setup code. Copy it again with the panel's Copy button.",
    err_permission: "Chrome needs your permission to reach Home Assistant. Try again and tap Allow.",
    err_unreachable: "Can't reach {addr}. Check that the add-on is running, that port 8100 is set in its Network settings, and that this computer is on the same network. If the address is wrong, use Home Assistant's IP address in the code.",
    err_token: "The add-on refused the token. It may have been renewed: copy the setup code again.",
    err_busy: "The add-on is running a check-in. Try again in a minute.",
    err_other: "The add-on answered: {e}",

    // Tutorial page
    t_title: "How to send your AliExpress login to Home Assistant",
    t_intro: "The AliExpress Coins add-on needs to be logged in to your account. Instead of logging in again in the add-on's small phone browser, this extension takes the login you already have in Chrome and sends it to the add-on. It takes about two minutes, once.",
    t_need: "You need",
    t_need_1: "The <b>AliExpress Coins</b> add-on, version 0.8.0 or newer, installed in Home Assistant.",
    t_need_2: "This computer on the same network as Home Assistant.",
    t_need_3: "AliExpress open and logged in in this Chrome.",
    t_s1: "Turn on the add-on's port",
    t_s1_body: "In Home Assistant, go to <b>Settings → Add-ons → AliExpress Coins</b> and open the <b>Configuration</b> tab. Under <b>Network</b>, type <code>8100</code> in the <code>8100/tcp</code> box, tap <b>Save</b> and then <b>Restart</b> the add-on.",
    t_s1_note: "This port only accepts a login import, and only with your token.",
    t_s2: "Copy the setup code",
    t_s2_body: "Open the <b>AliExpress</b> panel in the Home Assistant sidebar. Open <b>Import login from a computer</b> at the bottom and tap <b>Copy</b> next to the setup code.",
    t_s2_note: "The code looks like <code>http://192.168.1.10:8100/#…</code>. If the part before <code>:8100</code> is not how this computer reaches Home Assistant, change it to Home Assistant's IP address.",
    t_s3: "Connect the extension",
    t_s3_body: "Click the extension's icon in the Chrome toolbar (pin it from the puzzle icon so it stays visible). Paste the code and click <b>Connect</b>. Chrome asks to allow access to that address: click <b>Allow</b>.",
    t_s4: "Send the login",
    t_s4_body: "With AliExpress logged in in this Chrome, open the extension and click <b>Send login to Home Assistant</b>. Then tap <b>Check in now</b> in the panel to confirm it works.",
    t_s4_note: "Repeat this step whenever the add-on says it needs a login again. The connection is kept.",
    t_alt: "Without the port",
    t_alt_body: "If you'd rather not turn the port on, click <b>Copy login to paste in the panel</b> in the extension and paste the text in the panel's <b>Import login from a computer</b> box.",
    t_trouble: "If something goes wrong",
    t_tr_1: "<b>Can't reach the address.</b> Check the add-on is running and the port is saved. Try Home Assistant's IP address in the code instead of a name like homeassistant.local.",
    t_tr_2: "<b>Token refused.</b> Someone tapped Make a new token in the panel. Copy the code again and paste it in the extension's Settings.",
    t_tr_3: "<b>Check-in says Login needed right after sending.</b> AliExpress may tie the login to the browser it was made in. Use the panel's Open browser to log in button instead.",
    t_safety: "About security",
    t_safety_body: "The login works like your password. The extension reads only AliExpress cookies and sends them only to the address in your code. Don't open port 8100 on your router, and use Make a new token in the panel if the code may have leaked.",
    t_open_popup: "Done? Click the extension's icon in the toolbar to start.",
  },
  pt: {
    title: "AliExpress Coins",
    subtitle: "Seu login no Home Assistant",
    help: "Tutorial",
    settings: "Configurações",
    back: "Voltar",

    setup_title: "Conectar ao Home Assistant",
    setup_1: "No Home Assistant, abra o painel <b>AliExpress</b>.",
    setup_2: "Abra <b>Importar login do computador</b> e toque em <b>Copiar</b> ao lado do código de configuração.",
    setup_3: "Cole o código abaixo.",
    code_label: "Código de configuração",
    connect: "Conectar",
    connecting: "Conectando…",
    setup_no_code: "Não aparece código no painel? Siga o tutorial: antes é preciso ligar a porta do add-on.",
    open_tutorial: "Abrir o tutorial completo",

    ali: "AliExpress neste navegador",
    ali_ok: "Logado",
    ali_until: "login válido até {date}",
    ali_no: "Não está logado",
    ali_login: "Entrar",
    ha: "Home Assistant",
    ha_ok: "Conectado",
    ha_checking: "Verificando…",
    ha_no: "Sem conexão",
    send: "Enviar login para o Home Assistant",
    sending: "Enviando…",
    sent: "Login enviado",
    sent_detail: "{n} cookies importados. O login do add-on vale até {date}. Faça um check-in no painel para testar.",
    copy_hint: "Sem porta no Home Assistant?",
    copy: "Copiar login para colar no painel",
    copied: "Copiado",
    copied_detail: "Cole no painel, em Importar login do computador.",

    settings_current: "Conectado a",
    settings_change: "Cole um código novo para trocar o endereço ou o token.",
    disconnect: "Desconectar",
    save: "Salvar",

    err_code: "Isso não é um código de configuração completo. Copie de novo com o botão Copiar do painel.",
    err_permission: "O Chrome precisa da sua permissão para acessar o Home Assistant. Tente de novo e clique em Permitir.",
    err_unreachable: "Não consegui acessar {addr}. Confira se o add-on está rodando, se a porta 8100 está definida na Rede dele e se este computador está na mesma rede. Se o endereço estiver errado, use o IP do Home Assistant no código.",
    err_token: "O add-on recusou o token. Ele pode ter sido trocado: copie o código de configuração de novo.",
    err_busy: "O add-on está fazendo um check-in. Tente de novo em um minuto.",
    err_other: "O add-on respondeu: {e}",

    t_title: "Como enviar seu login do AliExpress para o Home Assistant",
    t_intro: "O add-on AliExpress Coins precisa estar logado na sua conta. Em vez de fazer login de novo no navegador de celular do add-on, esta extensão pega o login que você já tem no Chrome e envia para o add-on. Leva uns dois minutos, uma vez só.",
    t_need: "Você precisa de",
    t_need_1: "O add-on <b>AliExpress Coins</b>, versão 0.8.0 ou mais nova, instalado no Home Assistant.",
    t_need_2: "Este computador na mesma rede que o Home Assistant.",
    t_need_3: "O AliExpress aberto e logado neste Chrome.",
    t_s1: "Ligue a porta do add-on",
    t_s1_body: "No Home Assistant, vá em <b>Configurações → Complementos → AliExpress Coins</b> e abra a aba <b>Configuração</b>. Em <b>Rede</b>, digite <code>8100</code> no campo <code>8100/tcp</code>, toque em <b>Salvar</b> e depois em <b>Reiniciar</b> o add-on.",
    t_s1_note: "Essa porta só aceita importar o login, e só com o seu token.",
    t_s2: "Copie o código de configuração",
    t_s2_body: "Abra o painel <b>AliExpress</b> na barra lateral do Home Assistant. Lá embaixo, abra <b>Importar login do computador</b> e toque em <b>Copiar</b> ao lado do código de configuração.",
    t_s2_note: "O código é parecido com <code>http://192.168.1.10:8100/#…</code>. Se a parte antes de <code>:8100</code> não for o endereço que este computador usa para acessar o Home Assistant, troque pelo IP do Home Assistant.",
    t_s3: "Conecte a extensão",
    t_s3_body: "Clique no ícone da extensão na barra do Chrome (fixe pelo ícone de quebra-cabeça para ela ficar sempre visível). Cole o código e clique em <b>Conectar</b>. O Chrome pede para permitir o acesso a esse endereço: clique em <b>Permitir</b>.",
    t_s4: "Envie o login",
    t_s4_body: "Com o AliExpress logado neste Chrome, abra a extensão e clique em <b>Enviar login para o Home Assistant</b>. Depois, toque em <b>Fazer check-in agora</b> no painel para confirmar.",
    t_s4_note: "Repita este passo sempre que o add-on disser que precisa de login. A conexão fica salva.",
    t_alt: "Sem ligar a porta",
    t_alt_body: "Se preferir não ligar a porta, clique em <b>Copiar login para colar no painel</b> na extensão e cole o texto no campo <b>Importar login do computador</b> do painel.",
    t_trouble: "Se algo der errado",
    t_tr_1: "<b>Não consegue acessar o endereço.</b> Confira se o add-on está rodando e se a porta foi salva. Tente usar o IP do Home Assistant no código, em vez de um nome como homeassistant.local.",
    t_tr_2: "<b>Token recusado.</b> Alguém tocou em Gerar novo token no painel. Copie o código de novo e cole em Configurações na extensão.",
    t_tr_3: "<b>O check-in diz Precisa fazer login logo depois de enviar.</b> O AliExpress pode amarrar o login ao navegador onde ele foi feito. Use o botão Abrir navegador para login do painel.",
    t_safety: "Sobre segurança",
    t_safety_body: "O login vale como a sua senha. A extensão lê só os cookies do AliExpress e envia só para o endereço do seu código. Não abra a porta 8100 no roteador e use Gerar novo token no painel se o código puder ter vazado.",
    t_open_popup: "Pronto? Clique no ícone da extensão na barra do Chrome para começar.",
  },
};

const LANG = navigator.language.toLowerCase().startsWith("pt") ? "pt" : "en";
const T = STRINGS[LANG];
const fmt = (s, v = {}) => s.replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");

function translatePage() {
  document.documentElement.lang = LANG === "pt" ? "pt-BR" : "en";
  document.querySelectorAll("[data-t]").forEach((el) => (el.textContent = T[el.dataset.t]));
  document.querySelectorAll("[data-h]").forEach((el) => (el.innerHTML = T[el.dataset.h]));
  document.querySelectorAll("[data-title]").forEach((el) => (el.title = el.ariaLabel = T[el.dataset.title]));
}
