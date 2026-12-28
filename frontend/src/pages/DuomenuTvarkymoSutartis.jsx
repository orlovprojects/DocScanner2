import LegalPage, { A, List, P } from "../components/LegalPage";

const EMAIL = "dokskenas@atlyginimoskaiciuokle.com";
const Mail = () => <A href={`mailto:${EMAIL}`}>{EMAIL}</A>;

const sections = [
  {
    id: "salys",
    title: "Šalys ir taikymas",
    body: (
      <>
        <P>
          Sutartis sudaroma tarp „DokSkenas“ kliento (toliau - Valdytojas) ir Denis Orlov, vykdančio individualią veiklą pagal pažymą Nr. 1292165 (toliau - Tvarkytojas).
        </P>
        <P>
          Ji yra <A to="/naudojimo-taisykles">Naudojimo taisyklių</A> dalis ir taikoma, kai Tvarkytojas, teikdamas paslaugą, tvarko asmens duomenis Valdytojo vardu.
          Jei klientas tvarko kitos įmonės apskaitą, jis patvirtina turintis teisę perduoti jos duomenis ir duoti nurodymus dėl jų.
        </P>
      </>
    ),
  },
  {
    id: "dalykas",
    title: "Kokie duomenys tvarkomi",
    body: (
      <List items={[
        <><b>Tikslas ir pobūdis:</b> dokumentų skaitmenizavimas, sąskaitų išrašymas, apskaita, darbo užmokestis, darbuotojų savitarna, deklaracijos, duomenų mainai su Valdytojo pasirinktomis sistemomis. Duomenys renkami, saugomi, atpažįstami, skaičiuojami, perduodami ir trinami.</>,
        <><b>Žmonės:</b> Valdytojo darbuotojai ir jų vaikai, pirkėjai, tiekėjai, mokėjimų siuntėjai ir gavėjai, jų atstovai.</>,
        <><b>Duomenys:</b> tapatybės ir kontaktiniai duomenys, asmens kodai, rekvizitai, sandoriai, banko operacijos, darbo santykių, darbo laiko ir atlyginimo duomenys.</>,
        <><b>Specialių kategorijų duomenys:</b> ligos ir nedarbingumo laikotarpiai, dalyvumo lygis, kiek jų reikia atlyginimui, garantijoms ir deklaracijoms.</>,
        <><b>Trukmė:</b> kol Valdytojas naudojasi paslauga ir kol duomenys ištrinami pagal 9 skyrių.</>,
      ]} />
    ),
  },
  {
    id: "nurodymai",
    title: "Valdytojo nurodymai",
    body: (
      <>
        <P>
          Tvarkytojas duomenis tvarko tik pagal dokumentuotus Valdytojo nurodymus. Nurodymais laikoma ši sutartis, Naudojimo taisyklės, Valdytojo pasirinkti nustatymai ir veiksmai sistemoje bei raštu pateikti prašymai.
        </P>
        <P>
          Kitaip duomenys tvarkomi tik tada, kai to reikalauja ES ar Lietuvos teisė. Apie tokį reikalavimą Tvarkytojas iš anksto praneša, jei teisė to nedraudžia. Jei nurodymas, Tvarkytojo nuomone, pažeidžia BDAR ar kitas duomenų apsaugos nuostatas, jis nedelsdamas apie tai informuoja Valdytoją.
        </P>
        <P>Valdytojas atsako už teisinį pagrindą tvarkyti duomenis, jų tikslumą ir žmonių informavimą.</P>
      </>
    ),
  },
  {
    id: "konfidencialumas",
    title: "Konfidencialumas ir saugumas",
    body: (
      <>
        <P>Prie duomenų prieiti gali tik asmenys, kuriems tai būtina ir kurie įsipareigoję saugoti konfidencialumą. Tvarkytojas taiko BDAR 32 straipsnį atitinkančias priemones:</P>
        <List items={[
          "Šifruotas ryšys (HTTPS)",
          "Atsarginės kopijos du kartus per dieną, šifruojamos AES-256",
          "Negrįžtamai užkoduoti naudotojų slaptažodžiai",
          "Prisijungimas prie serverio tik SSH raktu ir ribojama prieiga prie duomenų bazės",
          "Duomenų atkūrimo iš atsarginių kopijų patikra",
          "Kiekvienos paskyros duomenų atskyrimas",
        ]} />
        <P>Tvarkytojas gali keisti priemones, jei bendras apsaugos lygis nesumažėja.</P>
      </>
    ),
  },
  {
    id: "subtvarkytojai",
    title: "Kiti tvarkytojai",
    body: (
      <>
        <P>
          Valdytojas bendrai leidžia pasitelkti kitus duomenų tvarkytojus. Aktualus jų sąrašas pateikiamas <A to="/privatumo-politika#gavejai">Privatumo politikoje</A>.
        </P>
        <P>
          Apie naują ar keičiamą tvarkytoją pranešama prieš 14 dienų el. paštu arba sistemoje. Per šį laiką Valdytojas gali pagrįstai paprieštarauti. Neradus sprendimo, jis gali nutraukti paslaugos naudojimą.
        </P>
        <P>Pasitelktam tvarkytojui sutartimi nustatomos iš esmės tokios pačios duomenų apsaugos pareigos. Už jo veiksmus Valdytojui atsako Tvarkytojas.</P>
      </>
    ),
  },
  {
    id: "perdavimas",
    title: "Perdavimas už EEE ribų",
    body: (
      <P>
        Už Europos ekonominės erdvės ribų duomenys perduodami tik laikantis BDAR V skyriaus: remiantis Europos Komisijos sprendimu dėl tinkamumo arba standartinėmis sutarčių sąlygomis.
      </P>
    ),
  },
  {
    id: "pagalba",
    title: "Pagalba Valdytojui",
    body: (
      <>
        <P>
          Gavęs žmogaus prašymą dėl Valdytojo duomenų, Tvarkytojas jį persiunčia Valdytojui ir pats į jį neatsako, nebent Valdytojas to paprašo. Tvarkytojas padeda įgyvendinti žmonių teises, atlikti poveikio duomenų apsaugai vertinimą ir konsultuotis su priežiūros institucija, atsižvelgdamas į turimą informaciją.
        </P>
      </>
    ),
  },
  {
    id: "pazeidimai",
    title: "Duomenų saugumo pažeidimai",
    body: (
      <>
        <P>
          Sužinojęs apie Valdytojo duomenų saugumo pažeidimą, Tvarkytojas praneša nepagrįstai nedelsdamas ir ne vėliau kaip per 48 valandas. Pranešime nurodoma:
        </P>
        <List items={[
          "Kas įvyko, kokie duomenys ir kiek žmonių gali būti paveikta, kiek tai žinoma",
          "Tikėtinos pasekmės",
          "Priemonės, kurių imtasi ar siūloma imtis",
        ]} />
        <P>Jei visos informacijos iš karto nėra, ji pateikiama dalimis. Priežiūros institucijai ir žmonėms praneša Valdytojas, o Tvarkytojas jam padeda.</P>
      </>
    ),
  },
  {
    id: "pabaiga",
    title: "Duomenų grąžinimas ir ištrynimas",
    body: (
      <P>
        Prieš baigdamas naudotis paslauga, Valdytojas gali atsisiųsti savo duomenis arba paprašyti pagalbos juos gauti. Gavęs prašymą panaikinti paskyrą, Tvarkytojas duomenis ištrina per 30 dienų, o iš atsarginių kopijų jie pašalinami dar per 30 dienų. Ilgiau saugoma tik tai, ką saugoti įpareigoja teisės aktai.
      </P>
    ),
  },
  {
    id: "auditas",
    title: "Patikrinimai",
    body: (
      <P>
        Valdytojo prašymu Tvarkytojas pateikia informaciją, reikalingą įrodyti, kad laikomasi BDAR 28 straipsnio. Jei jos nepakanka, Valdytojas arba jo įgaliotas, konfidencialumo įsipareigojęs auditorius gali atlikti patikrinimą. Dėl laiko ir apimties susitariama prieš 30 dienų, nebent patikrinimo reikalauja priežiūros institucija arba įvyko pažeidimas.
      </P>
    ),
  },
  {
    id: "baigiamosios",
    title: "Baigiamosios nuostatos",
    body: (
      <>
        <P>
          Sutartis įsigalioja, kai klientas pradeda naudotis paslauga, ir galioja, kol Tvarkytojas tvarko jo duomenis. Jei dėl asmens duomenų ji prieštarauja Naudojimo taisyklėms, taikoma ši sutartis. Šalių atsakomybę žmonėms nustato BDAR 82 straipsnis. Sutarčiai taikoma Lietuvos Respublikos teisė.
        </P>
        <P>Klausimai ir prašymas gauti pasirašytą egzempliorių: <Mail />.</P>
      </>
    ),
  },
];

const DuomenuTvarkymoSutartis = () => (
  <LegalPage
    title="Duomenų tvarkymo sutartis"
    metaTitle="Duomenų tvarkymo sutartis (BDAR 28 str.) - DokSkenas"
    description="Sąlygos, kuriomis DokSkenas tvarko asmens duomenis klientų vardu pagal BDAR 28 straipsnį."
    path="/duomenu-tvarkymo-sutartis"
    updated="2026 m. gruodžio 28 d."
    updatedIso="2026-12-28"
    intro={(
      <P>
        Kai į „DokSkenas“ įkeliate sąskaitas, darbuotojų ar pirkėjų duomenis, jų valdytojas esate jūs, o mes juos tvarkome jūsų vardu. Ši sutartis pagal BDAR 28 straipsnį nustato, kaip tai darome.
      </P>
    )}
    sections={sections}
  />
);

export default DuomenuTvarkymoSutartis;
