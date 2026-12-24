import { useState } from "react";
import { Helmet } from "react-helmet";
import { Link } from "react-router-dom";
import { Dialog } from "@mui/material";
import PlayCircleIcon from "@mui/icons-material/PlayCircle";
import { publicApi } from "../api/endpoints"; // axios instance
import "../styles/DarboUzmokescioApskaita.css";

const PAGE_URL = "https://atlyginimoskaiciuokle.com/darbo-uzmokescio-apskaita";
const PAGE_TITLE = "Darbo užmokesčio apskaita - automatizuota programa | DokSkenas";
const PAGE_DESCRIPTION =
  "Automatizuota darbo užmokesčio apskaita: grafikai, tabeliai, atlyginimai, SAM, GPM313 ir SDUP vienoje programoje. Nuo 20 € per mėnesį, 30 dienų nemokamai.";

// YouTube video ID, pvz. "dQw4w9WgXcQ".
// Kol tuščia, nuoroda matoma tik localhost (npm run dev), o svetainėje paslėpta.
const VIDEO_APZVALGA = "";
const VIDEO_PEREJIMAS = "";
const SHOW_EMPTY_VIDEOS = import.meta.env.DEV;

const VIDEOS = [
  { id: VIDEO_APZVALGA, title: "Kaip veikia modulis?", adName: "DU_LP_video_apzvalga" },
  { id: VIDEO_PEREJIMAS, title: "Kaip pereiti iš kitos programos?", adName: "DU_LP_video_perejimas" },
].filter(({ id }) => id || SHOW_EMPTY_VIDEOS);
const MIGRATION_VIDEO = VIDEOS.find(({ adName }) => adName === "DU_LP_video_perejimas");

const REGISTER_PATH = "/registruotis";
const DAS_PATH = "/tinklarastis/darbo-apmokeimo-sistemos-das-dokumento-generatorius";

// Kaina
const PRICE_PER_EMPLOYEE = 2;
const PRICE_MIN = 20;
const PRICE_TIER_FROM = 100; // nuo 101-o darbuotojo taikoma mažesnė kaina
const PRICE_PER_EMPLOYEE_TIER = 1;

// Pavyzdinis skaičiavimas (2027 m.)
const MMA = 1245;
const NPD_MAX = 747;
const NPD_COEF = 0.49;
const GPM_RATE = 0.2;
const SODRA_RATE = 0.195;
const HOURLY_RATE = 12;
const OVERTIME_COEF = 1.5;
const OTHER_WEEKS_HOURS = 120; // sausio norma 160 val. be rodomos savaitės
const DAY_NORM = 8;

const WEEK_DAYS = [
  { short: "Pr", full: "Pirmadienis" },
  { short: "An", full: "Antradienis" },
  { short: "Tr", full: "Trečiadienis" },
  { short: "Kt", full: "Ketvirtadienis" },
  { short: "Pn", full: "Penktadienis" },
];

const MONTHS = [
  "sausio", "vasario", "kovo", "balandžio", "gegužės", "birželio",
  "liepos", "rugpjūčio", "rugsėjo", "spalio", "lapkričio", "gruodžio",
];

// Einamasis mėnuo, bet ne anksčiau nei 2027 m. sausis
const getCurrentPeriod = () => {
  const now = new Date();
  if (now.getFullYear() < 2027) return "2027 m. sausio";
  return `${now.getFullYear()} m. ${MONTHS[now.getMonth()]}`;
};

const AUTO_STEPS = [
  { name: "Grafikas sudarytas", note: "4 darbuotojai" },
  { name: "Tabelis užpildytas", note: "640 val." },
  { name: "Mokesčiai apskaičiuoti", note: "GPM ir Sodra" },
  { name: "Deklaracijos paruoštos", note: "SAM, GPM313, SDUP" },
];

// Suma pirmame ekrane: skaitmenys "atsisuka" nuo 0 iki galutinio (grynas CSS)
const SUM_DIGITS = [
  { char: "4", roll: "2\n7\n0" },
  { char: "\u00a0" },
  { char: "8", roll: "5\n1\n9\n0" },
  { char: "1", roll: "6\n3\n8\n0" },
  { char: "2", roll: "9\n4\n7\n0" },
  { char: "," },
  { char: "0", roll: "3\n8\n5\n0" },
  { char: "9", roll: "1\n6\n2\n0" },
  { char: "\u00a0€" },
];

const DECLARATIONS = [
  { name: "SAM", note: "įmokos Sodrai" },
  { name: "GPM313", note: "mėnesio GPM" },
  { name: "SDUP", note: "atlygio skaidrumas" },
  { name: "1-SD", note: "priėmimas į darbą" },
  { name: "2-SD", note: "atleidimas" },
  { name: "NP-SD2", note: "ligos išmokos" },
  { name: "9-SD", note: "vaiko priežiūra, tėvystė" },
  { name: "12-SD", note: "nedraudiminiai laikotarpiai" },
  { name: "GPM312", note: "metinė GPM" },
];

const TABS = ["Grafikas", "Tabelis", "Atlyginimai", "Deklaracijos"];

// R - rytinė, V - vakarinė, P - poilsis
const SHIFTS = [
  { name: "Rasa", days: ["R", "R", "R", "P", "V"] },
  { name: "Tomas", days: ["V", "V", "P", "R", "R"] },
  { name: "Ieva", days: ["R", "P", "V", "V", "R"] },
  { name: "Marius", days: ["P", "V", "R", "R", "V"] },
];

const SALARIES = [
  { name: "Rasa P.", gross: "1 920,00", gpm: "300,75", sodra: "374,40", net: "1 244,85" },
  { name: "Tomas K.", gross: "2 450,00", gpm: "458,69", sodra: "477,75", net: "1 513,56" },
  { name: "Ieva J.", gross: "1 300,00", gpm: "115,99", sodra: "253,50", net: "930,51" },
  { name: "Marius B.", gross: "1 680,00", gpm: "229,23", sodra: "327,60", net: "1 123,17" },
];

const SUBMISSIONS = [
  { name: "SAM", to: "Sodra", sent: true },
  { name: "GPM313", to: "VMI", sent: true },
  { name: "SDUP", to: "Sodra", sent: false },
];

const AUTOMATION = [
  { auto: "Sudaro grafiką pagal taisykles ir darbo laiko normą", user: "Išsirinkti variantą" },
  { auto: "Užpildo tabelį iš grafiko bei darbuotojų prašymų iš eSavitarnos", user: "Patvirtinti tabelį" },
  { auto: "Apskaičiuoja atlyginimus, viršvalandžius, GPM ir Sodrą", user: "Patikrinti ir išmokėti" },
  { auto: "Paruošia SAM, GPM313, SDUP ir kitas deklaracijas", user: "Išsiųsti ir pasirašyti" },
  { auto: "Pateikia algalapius darbuotojų savitarnoje", user: "Nieko" },
];

// Laiko matavimas: vieno mėnesio DU valandomis, seniau ir su DokSkenu.
// Įrašius darbuotojų skaičių, vietoj "0 perrašymų ranka" rodomas sutaupytas laikas.
const TIME_TEST = { before: 10, after: 2.3, employees: 64 };

const formatHours = (h) => String(h).replace(".", ",");

const NUMBERS = [
  {
    value: 5,
    label: "darbai atliekami automatiškai",
    note: "Grafikas, tabelis, atlyginimai, deklaracijos ir algalapiai",
  },
  TIME_TEST.employees
    ? {
        value: `${Math.round((1 - TIME_TEST.after / TIME_TEST.before) * 100)}\u00a0%`,
        label: "mažiau laiko DU apskaitai",
        note: `Pagal mūsų testą su 53 darbuotojų apskaita`,
      }
    : {
        value: "96 %",
        label: "mažesnė klaidų tikimybė",
        note: "Grafiko valandos pačios pasiekia tabelį, atlyginimus ir deklaracijas",
      },
  {
    value: "96 %",
    label: "mažesnė klaidų tikimybė",
    note: "Sistema neleis teikti deklaracijas su klaidomis",
  },
];

const MIGRATION_FILES = [
  { name: "SAM", from: "Sodra" },
  { name: "1-SD", from: "Sodra" },
  { name: "GPM313", from: "EDS" },
  { name: "GPM312", from: "EDS" },
];

const MIGRATION_STEPS = [
  { title: "Įkeliate failus.", text: "Juos atsisiunčiate iš Sodros ir EDS paskyrų." },
  { title: "Patikrinate.", text: "Sistema parodo, ką rado, ir paklausia, jei kas nors nesutampa." },
  {
    title: "Papildote.",
    text: "Ranka įrašote tik tai, ko deklaracijose nėra, pavyzdžiui, atostogų likučius.",
  },
];

const FAQ = [
  {
    q: "Ar galiu pereiti metų viduryje?",
    a: "Taip. Iš šių metų deklaracijų perkeliamos pajamos ir GPM nuo sausio 1\u00a0d., todėl metinė GPM312 bus pilna.",
  },
  {
    q: "Ko reikia perėjimui?",
    a: "Šių metų Sodros ataskaitų ir EDS deklaracijų failų bei atostogų likučių iš senos programos.",
  },
  {
    q: "Ar tinka suminei darbo laiko apskaitai?",
    a: "Taip. Grafikas sudaromas visam apskaitos laikotarpiui, o viršvalandžiai skaičiuojami jam pasibaigus.",
  },
  {
    q: "Ar DAS generatorius tikrai nemokamas?",
    a: "Taip, DAS dokumentą sugeneruosite nemokamai. Mėnesiniam SDUP reikia DU plano arba bandomojo laikotarpio.",
  },
];

const JSON_LD = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "SoftwareApplication",
      name: "DokSkenas - darbo užmokesčio apskaita",
      url: PAGE_URL,
      description: PAGE_DESCRIPTION,
      applicationCategory: "BusinessApplication",
      operatingSystem: "Web",
      inLanguage: "lt",
      offers: { "@type": "Offer", price: String(PRICE_MIN), priceCurrency: "EUR" },
    },
    {
      "@type": "FAQPage",
      mainEntity: FAQ.map(({ q, a }) => ({
        "@type": "Question",
        name: q,
        acceptedAnswer: { "@type": "Answer", text: a },
      })),
    },
  ],
};

const formatEur = (value) => {
  const [int, dec] = (Math.round((value + 1e-9) * 100) / 100).toFixed(2).split(".");
  return `${int.replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0")},${dec}\u00a0€`;
};

const calcExample = (hours) => {
  const overtime = hours.reduce((sum, h) => sum + Math.max(h - DAY_NORM, 0), 0);
  const regular = OTHER_WEEKS_HOURS + hours.reduce((sum, h) => sum + Math.min(h, DAY_NORM), 0);
  const gross = regular * HOURLY_RATE + overtime * HOURLY_RATE * OVERTIME_COEF;
  const npd = gross <= MMA ? NPD_MAX : Math.max(NPD_MAX - NPD_COEF * (gross - MMA), 0);
  const gpm = Math.max(gross - npd, 0) * GPM_RATE;
  const sodra = gross * SODRA_RATE;
  return { total: regular + overtime, overtime, gross, gpm, sodra, net: gross - gpm - sodra };
};

const calcPrice = (employees) => {
  const base = Math.min(employees, PRICE_TIER_FROM) * PRICE_PER_EMPLOYEE;
  const extra = Math.max(employees - PRICE_TIER_FROM, 0) * PRICE_PER_EMPLOYEE_TIER;
  return Math.max(base + extra, PRICE_MIN);
};

const trackClick = (adName) => {
  publicApi.post("/api/track-click/", { ad_name: adName }).catch(() => {});
};

const CheckIcon = ({ className = "" }) => (
  <svg className={`dul-check ${className}`} width="26" height="26" viewBox="0 0 26 26" fill="none" aria-hidden="true">
    <circle cx="13" cy="13" r="12" />
    <path d="M8 13.5l3.4 3.3L18.5 10" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const RegisterButton = ({ place, className = "" }) => (
  <Link
    className={`dul-btn dul-btn-dark ${className}`}
    to={REGISTER_PATH}
    onClick={() => trackClick(`DU_LP_registruotis_${place}`)}
  >
    Išbandyti 30 dienų nemokamai
  </Link>
);

const VideoLink = ({ title, onClick }) => (
  <button type="button" className="dul-video-link" onClick={onClick}>
    <PlayCircleIcon aria-hidden="true" sx={{ fontSize: 26, color: "error.main" }} />
    <span>{title}</span>
  </button>
);

const DarboUzmokescioApskaita = () => {
  const [activeTab, setActiveTab] = useState(1);
  const [hours, setHours] = useState([8, 8, 8, 8, 8]);
  const [employees, setEmployees] = useState(12);
  const [video, setVideo] = useState(null); // { id, title }

  const example = calcExample(hours);

  const changeHours = (index, diff) => {
    setHours((prev) => prev.map((h, i) => (i === index ? Math.min(12, Math.max(0, h + diff)) : h)));
  };

  const openVideo = (item) => {
    trackClick(item.adName);
    setVideo(item);
  };

  return (
    <div className="dul">
      <Helmet>
        <html lang="lt" />
        <title>{PAGE_TITLE}</title>
        <meta name="description" content={PAGE_DESCRIPTION} />
        <link rel="canonical" href={PAGE_URL} />
        <meta property="og:type" content="website" />
        <meta property="og:locale" content="lt_LT" />
        <meta property="og:url" content={PAGE_URL} />
        <meta property="og:title" content="Automatizuota darbo užmokesčio apskaita" />
        <meta property="og:description" content="Nuo grafiko iki deklaracijų vienoje programoje." />
        <meta property="og:image" content="https://atlyginimoskaiciuokle.com/og-darbo-uzmokestis.png" />
        <meta property="og:image:width" content="1200" />
        <meta property="og:image:height" content="630" />
        <meta name="twitter:card" content="summary_large_image" />
        <script type="application/ld+json">{JSON.stringify(JSON_LD)}</script>
      </Helmet>

      {/* Pirmas ekranas */}
      <section className="dul-hero">
        <div className="dul-wrap dul-split">
          <div>
            <h1>Automatizuota darbo užmokesčio apskaita nuo grafiko iki deklaracijų</h1>
            <p className="dul-lead">
              DokSkenas pats sudaro grafiką, užpildo tabelį, apskaičiuoja atlyginimus ir paruošia
              deklaracijas. Jums lieka patikrinti ir patvirtinti.
            </p>
            <div className="dul-actions">
              <RegisterButton place="hero" />
            </div>
            {VIDEOS.length > 0 && (
              <div className="dul-videos">
                {VIDEOS.map((item) => (
                  <VideoLink key={item.title} title={item.title} onClick={() => openVideo(item)} />
                ))}
              </div>
            )}
            <p className="dul-note">2&nbsp;€ už darbuotoją per mėnesį, mažiausiai 20&nbsp;€</p>
          </div>

          <div className="dul-stage">
            <div className="dul-card">
              <div className="dul-card-head">
                <b>{getCurrentPeriod()} atlyginimai</b>
                <span className="dul-status">
                  <span className="dul-pill is-progress" aria-hidden="true">Skaičiuojama</span>
                  <span className="dul-pill is-done">Apskaičiuota</span>
                </span>
              </div>
              <div className="dul-card-label">Išmokėti į rankas</div>
              <div className="dul-card-sum" role="img" aria-label="4 812,09 €">
                {SUM_DIGITS.map(({ char, roll }, i) =>
                  roll ? <span key={i}><i data-roll={roll}>{char}</i></span> : char
                )}
              </div>
              <ul>
                {AUTO_STEPS.map(({ name, note }) => (
                  <li key={name}>
                    <CheckIcon />
                    <b>{name}</b>
                    <span>{note}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      </section>

      {/* Deklaracijos */}
      <div className="dul-wrap">
        <div className="dul-declarations">
          <p>Paruošia deklaracijas Sodrai ir VMI</p>
          <div className="dul-ticker">
            {/* antra kopija reikalinga, kad juosta suktųsi be pertrūkio */}
            {[false, true].map((isCopy) => (
              <ul key={String(isCopy)} aria-hidden={isCopy}>
                {DECLARATIONS.map(({ name, note }) => (
                  <li key={name}><strong>{name}</strong> {note}</li>
                ))}
              </ul>
            ))}
          </div>
        </div>
      </div>

      {/* Kaip veikia */}
      <section className="dul-section" id="kaip-veikia">
        <div className="dul-wrap">
          <h2 className="is-center">Duomenis suvedate vieną kartą, toliau viskas vyksta automatiškai</h2>
          <p className="dul-sub">
            Valandos iš grafiko keliauja į tabelį, iš tabelio į atlyginimus, iš atlyginimų į
            deklaracijas. Nieko nereikia perrašinėti.
          </p>

          <div className="dul-tabs" role="group" aria-label="Pasirinkite žingsnį">
            {TABS.map((name, i) => (
              <button key={name} type="button" aria-pressed={activeTab === i} onClick={() => setActiveTab(i)}>
                {name}
              </button>
            ))}
          </div>

          <div className="dul-panel" hidden={activeTab !== 0}>
            <div>
              <h3>Grafikas susidaro pagal jūsų taisykles</h3>
              <p>
                Vieną kartą nurodykite, kiek žmonių reikia pamainoje ir kas kada negali dirbti. Sistema
                pati sudarys kelis grafiko variantus, o jūs išsirinksite tinkamiausią. Tinka ir suminei
                darbo laiko apskaitai.
              </p>
            </div>
            <div className="dul-card">
              <b>Sausio 4-8 d.</b>
              <div className="dul-shifts">
                <span />
                {WEEK_DAYS.map(({ short }) => <small key={short}>{short}</small>)}
                {SHIFTS.map(({ name, days }) => [
                  <b key={name}>{name}</b>,
                  ...days.map((shift, i) => (
                    <span key={`${name}-${WEEK_DAYS[i].short}`} className={`is-${shift}`}>{shift}</span>
                  )),
                ])}
              </div>
              <div className="dul-legend">
                <span><i className="is-R" />R - rytinė 7-15</span>
                <span><i className="is-V" />V - vakarinė 15-23</span>
              </div>
            </div>
          </div>

          <div className="dul-panel" hidden={activeTab !== 1}>
            <div>
              <h3>Pakeiskite valandas, atlyginimas persiskaičiuos</h3>
              <p>
                Tabelis automatiškai užsipildo iš grafiko. Jei Rasa antradienį dirbo ilgiau, pataisykite
                vieną langelį. Viršvalandžius, GPM ir Sodros įmokas sistema perskaičiuos iš karto.
              </p>
              <p><b>Pabandykite patys: spauskite + ir -</b></p>
            </div>
            <div className="dul-card">
              <div className="dul-card-head">
                <b>Rasa Petrauskienė</b>
                <span>{HOURLY_RATE}&nbsp;€ per valandą</span>
              </div>
              <div className="dul-days">
                {WEEK_DAYS.map(({ short, full }, i) => (
                  <div key={short} className={hours[i] === DAY_NORM ? "" : "is-changed"}>
                    <small>{short}</small>
                    <button type="button" aria-label={`${full}: pridėti valandą`} onClick={() => changeHours(i, 1)}>+</button>
                    <strong>{hours[i]}</strong>
                    <button type="button" aria-label={`${full}: atimti valandą`} onClick={() => changeHours(i, -1)}>−</button>
                  </div>
                ))}
              </div>
              <dl aria-live="polite">
                <div><dt>Valandos (viršvalandžiai)</dt><dd>{example.total} ({example.overtime})</dd></div>
                <div><dt>Atlyginimas ant popieriaus</dt><dd>{formatEur(example.gross)}</dd></div>
                <div><dt>GPM</dt><dd>{formatEur(example.gpm)}</dd></div>
                <div><dt>Sodra</dt><dd>{formatEur(example.sodra)}</dd></div>
                <div className="is-total"><dt>Į rankas už sausį</dt><dd>{formatEur(example.net)}</dd></div>
              </dl>
            </div>
          </div>

          <div className="dul-panel" hidden={activeTab !== 2}>
            <div>
              <h3>Atlyginimai apskaičiuojami patys</h3>
              <p>
                Patvirtinus tabelį, sistema apskaičiuoja atlyginimus, NPD, GPM ir Sodros įmokas pagal
                2027 m. tarifus. Darbuotojai algalapius mato savitarnoje, o jums lieka patikrinti ir
                išmokėti.
              </p>
            </div>
            <div className="dul-card dul-table-scroll">
              <table className="dul-salaries">
                <thead>
                  <tr>
                    <th scope="col">Darbuotojas</th>
                    <th scope="col">Bruto</th>
                    <th scope="col">GPM</th>
                    <th scope="col">Sodra</th>
                    <th scope="col">Į rankas</th>
                  </tr>
                </thead>
                <tbody>
                  {SALARIES.map(({ name, gross, gpm, sodra, net }) => (
                    <tr key={name}>
                      <th scope="row">{name}</th>
                      <td>{gross}</td>
                      <td>{gpm}</td>
                      <td>{sodra}</td>
                      <td>{net}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <th scope="row">Iš viso</th>
                    <td>7 350,00</td>
                    <td>1 104,66</td>
                    <td>1 433,25</td>
                    <td>4 812,09</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </div>

          <div className="dul-panel" hidden={activeTab !== 3}>
            <div>
              <h3>Deklaracijos tiesiai į Sodrą ir VMI</h3>
              <p>
                Deklaracijos automatiškai susidaro iš apskaičiuotų atlyginimų. Išsiųskite jas iš
                DokSkeno, o Sodros ar VMI sistemoje liks tik pasirašyti.
              </p>
            </div>
            <div className="dul-card">
              <ul className="dul-submissions">
                {SUBMISSIONS.map(({ name, to, sent }) => (
                  <li key={name}>
                    <strong>{name}</strong>
                    <span>{to}</span>
                    <span className={sent ? "dul-pill" : "dul-pill is-dark"}>{sent ? "Išsiųsta" : "Siųsti"}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          <p className="dul-example">Visi vardai ir sumos yra pavyzdiniai</p>
        </div>
      </section>

      {/* Automatizacija */}
      <section className="dul-section">
        <div className="dul-wrap is-narrow">
          <h2 className="is-center">Programa dirba, jūs tvirtinate</h2>
          <table className="dul-automation">
            <thead>
              <tr>
                <th scope="col">DokSkenas padaro automatiškai</th>
                <th scope="col">Jums lieka</th>
              </tr>
            </thead>
            <tbody>
              {AUTOMATION.map(({ auto, user }) => (
                <tr key={auto}>
                  <th scope="row"><div><CheckIcon /><span>{auto}</span></div></th>
                  <td>{user}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Perėjimas */}
      <section className="dul-section" id="perejimas">
        <div className="dul-wrap dul-split">
          <div className="dul-migration">
            <ul>
              {MIGRATION_FILES.map(({ name, from }) => (
                <li key={name}>
                  <svg width="22" height="26" viewBox="0 0 22 26" fill="none" stroke="#c4252b" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true">
                    <path d="M2 3a2 2 0 0 1 2-2h10l6 6v16a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Z M14 1v6h6" />
                  </svg>
                  <b>{name}</b>
                  <span>{from}</span>
                </li>
              ))}
            </ul>
            <div className="dul-found">
              <CheckIcon />
              <span>Rasti 4 darbuotojai, jų pajamos ir GPM nuo sausio 1&nbsp;d.</span>
            </div>
          </div>
          <div>
            <h2>Perėjimas iš kitos programos beveik automatinis</h2>
            <p className="dul-text">
              Įkelkite jau pateiktas Sodros ataskaitas ir EDS deklaracijas. DokSkenas pats ištrauks
              darbuotojus, jų pajamas ir sumokėtus mokesčius.
            </p>
            <ol className="dul-steps">
              {MIGRATION_STEPS.map(({ title, text }, i) => (
                <li key={title}>
                  <strong aria-hidden="true">{i + 1}</strong>
                  <span><b>{title}</b> {text}</span>
                </li>
              ))}
            </ol>
            {MIGRATION_VIDEO && (
              <div className="dul-videos">
                <VideoLink title={MIGRATION_VIDEO.title} onClick={() => openVideo(MIGRATION_VIDEO)} />
              </div>
            )}
          </div>
        </div>
      </section>

      {/* DAS ir SDUP */}
      <section className="dul-dark" id="das-sdup">
        <div className="dul-wrap">
          <h2>Pasiruoškite atlygio skaidrumo reikalavimams</h2>
          <div className="dul-dark-grid">
            <div className="is-pink">
              <h3>DAS dokumentas nemokamai</h3>
              <p>
                Automatiškai sugeneruokite darbo apmokėjimo sistemą su pareigybių grupėmis ir atlygio
                intervalais pagal savo įmonės duomenis iš Sodros ataskaitų.
              </p>
              <Link className="dul-btn dul-btn-dark" to={DAS_PATH} onClick={() => trackClick("DU_LP_das")}>
                Sukurti DAS
              </Link>
            </div>
            <div>
              <h3>SDUP kiekvieną mėnesį</h3>
              <p>
                Skaidraus darbo užmokesčio pranešimas automatiškai susidaro iš tų pačių atlyginimų.
                Iš DokSkeno jį išsiųsite tiesiai į Sodrą.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Savitarna */}
      <section className="dul-section is-after-dark">
        <div className="dul-wrap dul-split">
          <div>
            <h2>Darbuotojai prašymus pateikia patys</h2>
            <p className="dul-text">
              Savitarnoje esavitarna.lt darbuotojas mato savo grafiką ir algalapį, prašo atostogų ar
              mamadienio. Jūs tik patvirtinate, o tabelis pasikeičia automatiškai.
            </p>
            <p className="dul-text">Programėlės diegti nereikia, užtenka telefono naršyklės.</p>
          </div>
          <div className="dul-savitarna">
            <img
              src="/images/esavitarna.webp"
              width="1080"
              height="1051"
              loading="lazy"
              decoding="async"
              alt="Darbuotojo savitarna: atostogų likutis, tėvadieniai, algalapiai ir prašymai"
            />
          </div>
        </div>
      </section>

      {/* Skaičiai */}
      <section className="dul-section">
        <div className="dul-wrap">
          <h2 className="is-center">Mažiau rankinio darbo kiekvieną mėnesį</h2>
          <ul className="dul-numbers">
            {NUMBERS.map(({ value, label, note }) => (
              <li key={label}>
                <strong>{value}</strong>
                <b>{label}</b>
                <span>{note}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* Kaina */}
      <section className="dul-section" id="kaina">
        <div className="dul-wrap">
          <div className="dul-price">
            <div>
              <h2>Mokate pagal darbuotojų skaičių</h2>
              <label htmlFor="dul-employees">
                <span>Darbuotojų skaičius</span>
                <strong>{employees}</strong>
              </label>
              <input
                id="dul-employees"
                type="range"
                min="1"
                max="200"
                value={employees}
                onChange={(e) => setEmployees(Number(e.target.value))}
              />
              <p>
                2&nbsp;€ už darbuotoją, mažiausiai 20&nbsp;€ per mėnesį. Nuo 101-o darbuotojo 1&nbsp;€.
              </p>
            </div>
            <div className="is-total">
              <div aria-live="polite">
                <strong>{calcPrice(employees)}&nbsp;€</strong>
                <span>per mėnesį</span>
              </div>
              <p>
                Grafikai, tabeliai, atlyginimai, deklaracijos, SDUP ir darbuotojų savitarna. Pirmos 30
                dienų nemokamos.
              </p>
              <RegisterButton place="kaina" />
            </div>
          </div>
        </div>
      </section>

      {/* DUK */}
      <section className="dul-section">
        <div className="dul-wrap dul-split is-top">
          <h2>Dažniausi klausimai</h2>
          <div className="dul-faq">
            {FAQ.map(({ q, a }, i) => (
              <details key={q} open={i === 0}>
                <summary>{q}<span aria-hidden="true">+</span></summary>
                <p>{a}</p>
              </details>
            ))}
          </div>
        </div>
      </section>

      <section className="dul-final">
        <h2>Kitą mėnesį atlyginimus apskaičiuos DokSkenas</h2>
        <RegisterButton place="apacia" />
      </section>

      <Dialog
        open={Boolean(video)}
        onClose={() => setVideo(null)}
        maxWidth="lg"
        fullWidth
        disableScrollLock={true}
        aria-label={video?.title}
      >
        {video && !video.id && <p style={{ margin: 0, padding: 48, textAlign: "center" }}>Čia bus vaizdo įrašas</p>}
        {video?.id && (
          <iframe
            style={{ display: "block", width: "100%", aspectRatio: "16 / 9", border: 0 }}
            src={`https://www.youtube-nocookie.com/embed/${video.id}?autoplay=1&rel=0`}
            title={video.title}
            allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
            allowFullScreen
          />
        )}
      </Dialog>
    </div>
  );
};

export default DarboUzmokescioApskaita;
