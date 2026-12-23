import { useRef, useState } from 'react';
import { Helmet } from 'react-helmet';
import { publicApi } from "../api/endpoints"; // axios instance
import "../styles/AtlyginimoSkaiciuokle2027.css";

/**
 * Atlyginimo skaičiuoklė 2027
 *
 * Progresinis GPM (20% / 25% / 32%) pagal 36/60 VDU ribas.
 * VSD 12,52% ir darbdavio įmokos su lubomis (aproksimacija: 5×VDU per mėn.).
 * PSD 6,98% be lubų. Papildoma pensija: 0% arba 3%.
 */

const VDU = 2522.15;
const MMA = 1245;

// NPD
const NPD_MAX = 747;
const NPD_COEF = 0.49;
const NPD_ZERO_FROM = MMA + NPD_MAX / NPD_COEF; // nuo šios sumos NPD = 0

// GPM ribos
const T1_MONTHLY = 3 * VDU; // 36 VDU / 12
const T2_MONTHLY = 5 * VDU; // 60 VDU / 12
const T1_ANNUAL = 36 * VDU;
const T2_ANNUAL = 60 * VDU;

const GPM_RATE_1 = 0.20;
const GPM_RATE_2 = 0.25;
const GPM_RATE_3 = 0.32;

const PSD_RATE = 0.0698;
const VSD_RATE = 0.1252;
const PENSION_RATE = 0.03;
const EMPLOYER_RATE = 0.0177;

const SITE_URL = "https://atlyginimoskaiciuokle.com";
const DU_PAGE = "/darbo-uzmokescio-apskaita";
const DU_YOUTUBE_ID = ""; // įrašius YouTube video ID, atsiras mygtukas „Kaip tai veikia?“

const PAGE_TITLE = "Atlyginimo skaičiuoklė 2027 - į rankas ir ant popieriaus";
const PAGE_DESCRIPTION =
  "Apskaičiuokite 2027 m. atlyginimą į rankas ir ant popieriaus. Sužinokite NPD, GPM, Sodros įmokas ir darbo vietos kainą.";

const JSON_LD = {
  "@context": "https://schema.org",
  "@type": "WebApplication",
  name: "Atlyginimo skaičiuoklė 2027",
  url: `${SITE_URL}/`,
  applicationCategory: "FinanceApplication",
  operatingSystem: "Web",
  inLanguage: "lt",
  offers: { "@type": "Offer", price: "0", priceCurrency: "EUR" },
};

const OTHER_CALCULATORS = [
  { name: "Atlyginimo skaičiuoklė 2026", href: "/2026" },
  { name: "Individualios veiklos skaičiuoklė", href: "/individualios-veiklos-skaiciuokle" },
  { name: "MB skaičiuoklė", href: "/mazosios-bendrijos-skaiciuokle" },
  { name: "GPM skaičiuoklė", href: "/gpm-skaiciuokle" },
  { name: "PVM skaičiuoklė", href: "/pvm-skaiciuokle" },
];

const fmt = (n) =>
  (Number.isFinite(n) ? n : 0).toLocaleString("lt-LT", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

const eur = (n) => `${fmt(n)} €`;

/** ---------------- Skaičiavimai ---------------- */

// NPD 2027 (negali būti didesnis už patį atlyginimą)
const calculateNPD = (gross, npdType) => {
  if (gross <= 0 || npdType === "none") return 0;

  let npd;
  if (npdType === "0-25") npd = 1127;
  else if (npdType === "30-55") npd = 1057;
  else if (gross <= MMA) npd = NPD_MAX;
  else npd = Math.max(NPD_MAX - NPD_COEF * (gross - MMA), 0);

  return Math.min(npd, gross);
};

// Darbuotojo įmokos (mėnesiui)
const calcContributions = (gross, pension) => {
  if (gross <= 0) return { vsd: 0, psd: 0, pensija: 0, employeeTotal: 0 };
  const vsd = Math.min(gross, T2_MONTHLY) * VSD_RATE;
  const psd = gross * PSD_RATE;
  const pensija = pension === "3" ? gross * PENSION_RATE : 0;
  return { vsd, psd, pensija, employeeTotal: vsd + psd + pensija };
};

// GPM (mėnesio dalys)
const calcIncomeTax = (gross, npdType) => {
  const npd = calculateNPD(gross, npdType);
  const taxable = Math.max(gross - npd, 0);

  const p1 = Math.min(taxable, T1_MONTHLY);
  const p2 = Math.min(Math.max(taxable - T1_MONTHLY, 0), T2_MONTHLY - T1_MONTHLY);
  const p3 = Math.max(taxable - T2_MONTHLY, 0);

  const parts = [
    { rate: 20, base: p1, tax: p1 * GPM_RATE_1 },
    { rate: 25, base: p2, tax: p2 * GPM_RATE_2 },
    { rate: 32, base: p3, tax: p3 * GPM_RATE_3 },
  ].filter((part) => part.tax > 0);

  return { npd, parts, gpm: parts.reduce((sum, part) => sum + part.tax, 0) };
};

const netFromGross = (gross, npdType, pension) => {
  if (gross <= 0) return 0;
  return gross - calcIncomeTax(gross, npdType).gpm - calcContributions(gross, pension).employeeTotal;
};

const getGrossFromNet = (net, npdType, pension) => {
  if (net <= 0) return 0;
  const worstTax = GPM_RATE_3 + PSD_RATE + VSD_RATE + (pension === "3" ? PENSION_RATE : 0);
  let lo = 0, hi = (net / (1 - worstTax)) * 1.5, mid = 0;
  for (let i = 0; i < 60; i++) {
    mid = (lo + hi) / 2;
    (netFromGross(mid, npdType, pension) > net) ? (hi = mid) : (lo = mid);
  }
  // Jei sveika euro suma duoda tą patį neto, rodome ją (1 245,00, o ne 1 245,01)
  const rounded = Math.round(mid);
  return Math.abs(netFromGross(rounded, npdType, pension) - net) < 0.005 ? rounded : mid;
};

/** ---------------- Puslapis ---------------- */

const AtlyginimoSkaiciuokle2027 = () => {
  const [salary, setSalary] = useState("");
  const [npdType, setNpdType] = useState("standard");
  const [pension, setPension] = useState("none"); // "none" | "3"
  const [salaryType, setSalaryType] = useState("gross"); // "gross" | "net"

  const handleSalaryChange = (event) => {
    const value = event.target.value.replace(/\s/g, "");
    if (/^\d{0,10}([.,]\d{0,2})?$/.test(value)) setSalary(value);
  };

  const isGross = salaryType === "gross";
  const salaryNumber = Number(salary.replace(",", ".")) || 0;
  const grossSalary = isGross ? salaryNumber : getGrossFromNet(salaryNumber, npdType, pension);

  const { gpm, npd, parts } = calcIncomeTax(grossSalary, npdType);
  const { vsd, psd, pensija, employeeTotal } = calcContributions(grossSalary, pension);
  const netSalary = grossSalary - gpm - employeeTotal;

  // Nuo 2026 m. įmokų lubos taikomos ir darbdaviui
  const employerContribution = Math.min(grossSalary, T2_MONTHLY) * EMPLOYER_RATE;
  const totalCost = grossSalary + employerContribution;

  // Greiti pasirinkimai: „Į rankas“ režime MMA ir VDU paverčiami neto suma
  const toInput = (gross) =>
    isGross ? gross : Math.round(netFromGross(gross, npdType, pension) * 100) / 100;
  const quickPicks = [
    { label: "MMA", value: toInput(MMA) },
    { label: "2 000 €", value: 2000 },
    { label: "VDU", value: toInput(VDU) },
    { label: "3 500 €", value: 3500 },
  ];

  const mainResult = isGross ? netSalary : grossSalary;

  const chart = [
    { label: "Į rankas", value: netSalary, color: "#138368" },
    { label: "GPM", value: gpm, color: "#E8A242" },
    { label: "VSD, PSD ir pensija", value: employeeTotal, color: "#8271BC" },
  ];

  const summary = [
    isGross ? ["Ant popieriaus", grossSalary] : ["Į rankas", netSalary],
    ["Taikomas NPD", npd],
    ["Pajamų mokestis (GPM)", gpm],
    ["VSD, PSD ir pensija", employeeTotal],
    ["Darbdavio įmoka (1,77 %)", employerContribution],
    ["Darbo vietos kaina", totalCost],
  ];

  return (
    <div className="ds27">
      <Helmet>
        <html lang="lt" />
        <title>{PAGE_TITLE}</title>
        <meta name="description" content={PAGE_DESCRIPTION} />
        <link rel="canonical" href={`${SITE_URL}/`} />
        <meta property="og:type" content="website" />
        <meta property="og:locale" content="lt_LT" />
        <meta property="og:url" content={`${SITE_URL}/`} />
        <meta property="og:title" content="Atlyginimo skaičiuoklė 2027" />
        <meta property="og:description" content="Sužinokite, kiek 2027 m. gausite į rankas." />
        <meta property="og:image" content={`${SITE_URL}/og-2027.png`} />
        <meta property="og:image:width" content="1200" />
        <meta property="og:image:height" content="630" />
        <meta name="twitter:card" content="summary_large_image" />
        <script type="application/ld+json">{JSON.stringify(JSON_LD)}</script>
      </Helmet>

      <div className="ds-wrap">
        <h1>Atlyginimo skaičiuoklė <span>2027</span></h1>
        <p className="ds-lead">
          Apskaičiuokite neto atlyginimą iš bruto arba atvirkščiai - su NPD, GPM ir Sodros įmokomis.{" "}
          <a href="/2026">2026 m. skaičiuoklė</a>
        </p>

        <div className="ds-calc">
          <div className="ds-form">
            <fieldset>
              <legend>Atlyginimo tipas</legend>
              <div className="ds-radio">
                <label>
                  <input
                    type="radio"
                    name="ds27-type"
                    value="gross"
                    checked={isGross}
                    onChange={() => setSalaryType("gross")}
                  />
                  Ant popieriaus
                </label>
                <label>
                  <input
                    type="radio"
                    name="ds27-type"
                    value="net"
                    checked={!isGross}
                    onChange={() => setSalaryType("net")}
                  />
                  Į rankas
                </label>
              </div>
            </fieldset>

            <div>
              <label htmlFor="ds27-salary">
                Mėnesio atlyginimas {isGross ? "ant popieriaus" : "į rankas"}
              </label>
              <div className="ds-amount">
                <input
                  id="ds27-salary"
                  type="text"
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder="0,00"
                  value={salary}
                  onChange={handleSalaryChange}
                />
                <span>€</span>
              </div>
              <div className="ds-picks">
                {quickPicks.map(({ label, value }) => (
                  <button
                    key={label}
                    type="button"
                    title={eur(value)}
                    aria-pressed={salaryNumber === value}
                    onClick={() => setSalary(String(value).replace(".", ","))}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            <label>
              Neapmokestinamasis pajamų dydis (NPD)
              <select value={npdType} onChange={(e) => setNpdType(e.target.value)}>
                <option value="standard">Standartinis</option>
                <option value="none">Netaikomas</option>
                <option value="30-55">30–55 % dalyvumo lygis (1 057 €)</option>
                <option value="0-25">0–25 % dalyvumo lygis (1 127 €)</option>
              </select>
            </label>

            <label>
              Papildomas pensijos kaupimas
              <select value={pension} onChange={(e) => setPension(e.target.value)}>
                <option value="none">Nekaupiu</option>
                <option value="3">Kaupiu 3 %</option>
              </select>
            </label>
          </div>

          <section className="ds-result">
            <div aria-live="polite" aria-atomic="true">
              <p className="ds-rt">{isGross ? "Atlyginimas į rankas" : "Atlyginimas ant popieriaus"}</p>
              <strong
                className="ds-total"
                style={mainResult >= 1e7 ? { fontSize: "clamp(22px, 5vw, 32px)" } : undefined}
              >
                {eur(mainResult)}
              </strong>
            </div>

            <div className="ds-bar" aria-hidden="true">
              {chart.map(({ label, value, color }) =>
                value > 0 && <span key={label} style={{ flexGrow: value, background: color }} />
              )}
            </div>

            <div className="ds-key">
              {chart.map(({ label, value, color }) => (
                <span key={label}>
                  <i style={{ background: color }} />
                  {label}
                  {grossSalary > 0 && (
                    <b>
                      {((100 * value) / grossSalary).toLocaleString("lt-LT", { maximumFractionDigits: 1 })} %
                    </b>
                  )}
                </span>
              ))}
            </div>

            <dl>
              {summary.map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{eur(value)}</dd>
                </div>
              ))}
            </dl>
          </section>
        </div>

        <DuBanner />

        <section className="ds-detail">
          <h2>Detalus atlyginimo skaičiavimas</h2>
          <table>
            <thead>
              <tr>
                <th>Atlyginimo dalis</th>
                <th>Tarifas</th>
                <th>Suma</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>Atlyginimas ant popieriaus</th>
                <td />
                <td>{eur(grossSalary)}</td>
              </tr>
              <tr>
                <th>NPD</th>
                <td />
                <td>{eur(npd)}</td>
              </tr>
              <tr>
                <th>Gyventojų pajamų mokestis</th>
                <td>{parts.map((part) => part.rate).join(" / ") || 0} %</td>
                <td>{eur(gpm)}</td>
              </tr>
              {parts.map(({ rate, base, tax }) => (
                <tr key={rate} className="ds-sub">
                  <th>GPM nuo {eur(base)}</th>
                  <td>{rate} %</td>
                  <td>{eur(tax)}</td>
                </tr>
              ))}
              <tr>
                <th>Valstybinis socialinis draudimas (VSD)</th>
                <td>12,52 %</td>
                <td>{eur(vsd)}</td>
              </tr>
              <tr>
                <th>Privalomasis sveikatos draudimas (PSD)</th>
                <td>6,98 %</td>
                <td>{eur(psd)}</td>
              </tr>
              <tr>
                <th>Papildomas pensijos kaupimas</th>
                <td>{pension === "3" ? 3 : 0} %</td>
                <td>{eur(pensija)}</td>
              </tr>
            </tbody>
            <tfoot>
              <tr>
                <th>Atlyginimas į rankas</th>
                <td />
                <td>{eur(netSalary)}</td>
              </tr>
            </tfoot>
          </table>
          <p>
            Skaičiavimas orientacinis. Metinės GPM ir VSD ribos padalytos iš 12. Skaičiuoklėje
            naudojamas 2027 m. VDU ({eur(VDU)}).
          </p>
        </section>

        <TaxInfo2027 grossSalary={grossSalary} npdType={npdType} pension={pension} />
      </div>
    </div>
  );
};

/** ---------------- DU modulio reklama ---------------- */
function DuBanner() {
  const dialogRef = useRef(null);
  const [videoOpen, setVideoOpen] = useState(false);

  const handleLearnMoreClick = () => {
    publicApi.post("/api/track-click/", { ad_name: "DU_suzinoti_daugiau_2027" }).catch(() => {});
  };

  const openVideo = () => {
    setVideoOpen(true);
    dialogRef.current.showModal();
  };

  return (
    <aside className="ds-du">
      <svg className="calendar" viewBox="0 0 96 92" fill="none" aria-hidden="true">
        <g transform="rotate(-7 40 44)">
          <rect x="7" y="12" width="70" height="64" rx="9" fill="#bba9fa" />
          <path d="M7 29h70v38q0 9-9 9H16q-9 0-9-9Z" fill="#f3f0ff" />
          <path d="M23 7v12M61 7v12" stroke="#8471bf" strokeWidth="6" strokeLinecap="round" />
          {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((i) => (
            <rect
              key={i}
              x={16 + 14 * (i % 4)}
              y={36 + 12 * Math.floor(i / 4)}
              width="9"
              height="7"
              rx="1.6"
              fill={[1, 4, 5, 8].includes(i) ? "#8874cc" : "#d7d0f0"}
            />
          ))}
        </g>
        <circle cx="71" cy="65" r="23" fill="#ffce91" stroke="#302d3e" strokeWidth="4" />
        <path
          d="M79 55c-14-7-19 26 0 20M60 62h14M60 68h13"
          stroke="#362c43"
          strokeWidth="3.6"
          strokeLinecap="round"
        />
      </svg>

      <div>
        <h2>Skaičiuojate atlyginimus visai komandai?</h2>
        <p>
          Su „DokSkenas“ DU moduliu automatiškai sudarysite darbo grafikus ir lengvai koreguosite
          tabelius. Atlyginimus ir mokesčius modulis apskaičiuos už jus.
        </p>
        <p>
          Čia pat automatiškai parengsite darbo apmokėjimo sistemą (DAS), pateiksite SDUP ir kitas
          deklaracijas.
        </p>
      </div>

      <div className="ds-actions">
        <a href={DU_PAGE} onClick={handleLearnMoreClick}>
          Apie DU modulį
          <svg aria-hidden="true" width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7">
            <path d="M2 10h15m-6-6 6 6-6 6" />
          </svg>
        </a>

        {DU_YOUTUBE_ID && (
          <>
            <button type="button" className="watch" aria-haspopup="dialog" onClick={openVideo}>
              <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                <circle cx="10" cy="10" r="8.5" stroke="currentColor" strokeWidth="1.5" />
                <path d="M8 6.5 14 10 8 13.5Z" fill="currentColor" />
              </svg>
              Kaip tai veikia?
            </button>
            <dialog
              ref={dialogRef}
              aria-label="DokSkenas DU"
              onClose={() => setVideoOpen(false)}
              onClick={(e) => e.target === dialogRef.current && dialogRef.current.close()}
            >
              <div>
                <header>
                  DokSkenas DU
                  <button type="button" aria-label="Uždaryti" onClick={() => dialogRef.current.close()}>×</button>
                </header>
                {videoOpen && (
                  <iframe
                    title="DokSkenas DU – vaizdo įrašas"
                    src={`https://www.youtube-nocookie.com/embed/${DU_YOUTUBE_ID}?autoplay=1&rel=0`}
                    allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
                    referrerPolicy="strict-origin-when-cross-origin"
                    allowFullScreen
                  />
                )}
              </div>
            </dialog>
          </>
        )}
      </div>
    </aside>
  );
}

/** ---------------- Informacinis blokas (SEO tekstas) ---------------- */
function TaxInfo2027({ grossSalary, npdType, pension }) {
  // Kol suma neįvesta, rodome 2 000 € pavyzdį
  const example = grossSalary || 2000;
  const standardNpd = calculateNPD(example, "standard");
  const withNpd = netFromGross(example, "standard", pension);
  const withoutNpd = netFromGross(example, "none", pension);
  const isIndividualNpd = ["0-25", "30-55"].includes(npdType);

  return (
    <section className="ds-tax">
      <h2>Kiek gausite į rankas su NPD ir be jo?</h2>
      <p>
        {grossSalary ? "Pagal jūsų skaičiavimą" : "Pavyzdys"} · {eur(example)} ant popieriaus ·{" "}
        {pension === "3" ? "kaupiant papildomus 3 % pensijai" : "papildomai nekaupiant pensijai"}
      </p>

      <dl className="npdCompare">
        <div>
          <dt>Taikant standartinį NPD</dt>
          <dd>{eur(withNpd)}</dd>
        </div>
        <div>
          <dt>Netaikant NPD</dt>
          <dd>{eur(withoutNpd)}</dd>
        </div>
        <div>
          <dt>Skirtumas per mėnesį</dt>
          <dd>{eur(withNpd - withoutNpd)}</dd>
        </div>
      </dl>

      {isIndividualNpd && (
        <p>
          <b>Palyginime rodomas standartinis NPD.</b> Viršutinėje lentelėje pritaikytas jūsų
          pasirinktas individualus NPD.
        </p>
      )}

      {standardNpd > 0 ? (
        <p>
          NPD – tai neapmokestinamasis pajamų dydis. Taikant {eur(standardNpd)} standartinį NPD,
          gyventojų pajamų mokestis (GPM) šiame pavyzdyje sumažėja {eur(withNpd - withoutNpd)}. VSD ir
          PSD įmokos nesikeičia.
        </p>
      ) : (
        <p>
          Pagal skaičiuoklėje naudojamą formulę nuo {eur(NPD_ZERO_FROM)} standartinis NPD lygus nuliui.
          Todėl abiem atvejais į rankas gaunate tiek pat.
        </p>
      )}

      <h3>Kas nutinka, jei NPD netaikomas?</h3>
      <p>
        Jei jums priklauso NPD, bet darbdavys jo netaiko, kas mėnesį į rankas gaunate mažiau.
        Deklaravus metines pajamas gali susidaryti grąžintina GPM permoka. Jei dirbate keliose
        darbovietėse ar gaunate premijų, metinis NPD gali būti mažesnis nei per metus pritaikytų NPD
        suma.{" "}
        <a
          href="https://www.vmi.lt/evmi/del-kokiu-priezasciu-sumazeja-metinis-npd"
          target="_blank"
          rel="noopener noreferrer"
        >
          VMI paaiškinimas ↗
        </a>
      </p>

      <h3>Kaip apskaičiuojamas mėnesio NPD 2027 m.?</h3>
      <p>
        Skaičiuoklėje, kai bruto atlyginimas neviršija {eur(MMA)}, taikomas iki {eur(NPD_MAX)}{" "}
        standartinis NPD. Uždirbant daugiau, kiekvienas papildomas euras NPD sumažina 49 centais, kol
        jis pasiekia nulį.
      </p>
      <p className="formula">NPD = 747 − 0,49 × (atlyginimas ant popieriaus − 1 245)</p>

      <h3>Kiek į rankas gausite uždirbdami minimalią algą 2027 m.?</h3>
      <p>
        2027 m. minimali mėnesinė alga (MMA) yra 1 245 € ant popieriaus. Pritaikius 747 € NPD ir
        papildomai nekaupiant pensijai, į rankas lieka 902,63 €. Tai 55,67 € daugiau nei 2026 m.
      </p>

      <h3>Kuo 2027 m. atlyginimas skiriasi nuo 2026 m.?</h3>
      <p>
        NPD formulė susieta su MMA, todėl net nepasikeitus algai į rankas galite gauti daugiau.
        Pavyzdžiui, nuo 2 000 € ant popieriaus 2026 m. gaunate 1 276,39 €, o 2027 m. jau 1 285,41 €.
      </p>

      <h3>Kaip iš atlyginimo į rankas apskaičiuoti sumą ant popieriaus?</h3>
      <p>
        Jei tariantis dėl darbo svarbu gauti, pavyzdžiui, 1 500 € per mėnesį po mokesčių, skaičiuoklėje
        pasirinkite „Į rankas“ ir įrašykite 1 500. Patikrinkite NPD ir pensijos kaupimo nustatymus.
        Rezultatas „Atlyginimas ant popieriaus“ parodys, kokios bruto sumos prašyti.
      </p>

      <h3>Kaip 3 % pensijų kaupimas keičia atlyginimą?</h3>
      <p>
        Kai atlyginimas ant popieriaus yra {eur(example)}, papildoma 3 % įmoka sudaro{" "}
        {eur(example * PENSION_RATE)} per mėnesį. Tiek sumažėja suma į rankas, jei kiti nustatymai
        nesikeičia.
      </p>

      <h3>VDU ir metinės pajamų ribos 2027 m.</h3>
      <p>
        Skaičiuoklėje vienas vidutinis darbo užmokestis (VDU) yra {eur(VDU)}. Lentelėje matote, kokia
        metinių pajamų dalis patenka į kiekvieną intervalą. Pavyzdžiui, viršijus 36 VDU, didesnis GPM
        tarifas taikomas tik ribą viršijančiai daliai.
      </p>
      <div className="ds-scroll" tabIndex={0} role="region" aria-label="Metiniai tarifai">
        <table>
          <thead>
            <tr>
              <th>Metinės pajamos</th>
              <th>Suma (€)</th>
              <th>GPM</th>
              <th>VSD</th>
              <th>PSD</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th>Iki 36 VDU</th>
              <td>iki {fmt(T1_ANNUAL)}</td>
              <td>20 %</td>
              <td>12,52 %</td>
              <td>6,98 %</td>
            </tr>
            <tr>
              <th>36–60 VDU</th>
              <td>{fmt(T1_ANNUAL)} – {fmt(T2_ANNUAL)}</td>
              <td>25 %</td>
              <td>12,52 %</td>
              <td>6,98 %</td>
            </tr>
            <tr>
              <th>Virš 60 VDU</th>
              <td>virš {fmt(T2_ANNUAL)}</td>
              <td>32 %</td>
              <td>0 %</td>
              <td>6,98 %</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h2 className="ds-faq">Dažniausi klausimai apie atlyginimą</h2>
      <details>
        <summary>Kodėl atlyginimas algalapyje skiriasi nuo skaičiuoklės rezultato?</summary>
        <p>
          Palyginkite bruto sumą, taikytą NPD ir pensijų įmoką. Jei dalį mėnesio sirgote, atostogavote
          ar gavote premiją, algalapyje gali būti kelios atskirai apskaičiuotos sumos. Skaičiuoklė
          remiasi viena mėnesio suma.
        </p>
      </details>
      <details>
        <summary>Ar NPD už vaikus padidins mėnesio atlyginimą?</summary>
        <p>
          Ne. Papildomas 1 044 € metinis NPD už vaiką taikomas deklaruojant metines pajamas. Jei turite
          pakankamai apmokestinamųjų pajamų, už kiekvieną vaiką sumokėsite iki 208,80 € mažiau GPM per
          metus.
        </p>
      </details>
      <details>
        <summary>Kodėl gaunant didelį atlyginimą suma metų eigoje keičiasi?</summary>
        <p>
          25 % GPM pradedamas taikyti tik tada, kai metinės pajamos viršija 36 VDU, todėl metų pradžioje
          į rankas gaunate daugiau. Skaičiuoklė rodo vidutinį mėnesio rezultatą.
        </p>
      </details>
      <details>
        <summary>Kaip apskaičiuoti atlyginimą pagal valandinį tarifą?</summary>
        <p>
          Jei visoms valandoms taikomas tas pats tarifas, padauginkite jį iš dirbtų valandų skaičiaus.
          Pavyzdžiui, 160 val. × 12 € = 1 920 € ant popieriaus. Įveskite šią sumą ir atskirai pridėkite
          priedus prie bruto atlyginimo, jei jų yra.
        </p>
      </details>
      <details>
        <summary>Kuo darbo vietos kaina skiriasi nuo bruto atlyginimo?</summary>
        <p>
          Prie sutartyje nurodyto bruto atlyginimo skaičiuoklė prideda darbdavio įmokas. Jos nėra
          išskaičiuojamos iš darbuotojo atlyginimo. Čia taikomas 1,77 % pavyzdinis tarifas.
        </p>
      </details>

      <nav className="ds-links" aria-label="Kitos skaičiuoklės">
        <h2>Kitos skaičiuoklės</h2>
        <div>
          {OTHER_CALCULATORS.map(({ name, href }) => (
            <a key={href} href={href}>{name}</a>
          ))}
        </div>
      </nav>
    </section>
  );
}

export default AtlyginimoSkaiciuokle2027;
