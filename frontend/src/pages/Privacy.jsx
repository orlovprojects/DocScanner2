import LegalPage, { A, H3, List, P, Table } from "../components/LegalPage";

const EMAIL = "dokskenas@atlyginimoskaiciuokle.com";
const Mail = () => <A href={`mailto:${EMAIL}`}>{EMAIL}</A>;

const sections = [
  {
    id: "valdytojas",
    title: "Kas atsako už jūsų duomenis",
    body: (
      <>
        <P>
          „DokSkenas“ paslaugą teikia Denis Orlov, vykdantis individualią veiklą pagal pažymą Nr. 1292165
          (toliau - „DokSkenas“ arba „mes“). Visais asmens duomenų klausimais rašykite <Mail />.
        </P>
        <P>Priklausomai nuo situacijos, mūsų vaidmuo skiriasi:</P>
        <List items={[
          <><b>Duomenų valdytojas</b> esame, kai tvarkome jūsų paskyros, mokėjimų, bendravimo ir svetainės naudojimo duomenis. Mes nustatome, kam ir kaip šie duomenys naudojami.</>,
          <><b>Duomenų tvarkytojas</b> esame, kai tvarkome duomenis, kuriuos į „DokSkenas“ įkelia arba suveda klientas: sąskaitas, banko išrašus, darbuotojų ir pirkėjų duomenis. Šių duomenų valdytojas yra klientas arba įmonė, kurios apskaitą jis tvarko, o mes veikiame tik pagal kliento nurodymus.</>,
        ]} />
        <P>Duomenų tvarkymo kliento vardu sąlygas nustato <A to="/duomenu-tvarkymo-sutartis">Duomenų tvarkymo sutartis</A>.</P>
      </>
    ),
  },
  {
    id: "duomenys",
    title: "Kokius duomenis tvarkome",
    body: (
      <>
        <H3>Paskyra ir bendravimas</H3>
        <List items={[
          "El. pašto adresas, vardas (jei nurodote) ir slaptažodis, kurį saugome tik negrįžtamai užkoduotą",
          "Įmonės rekvizitai: pavadinimas, kodas, PVM kodas, adresas, banko sąskaita",
          "Jūsų užklausos ir susirašinėjimas su mumis",
        ]} />
        <H3>Mokėjimai</H3>
        <List items={[
          "Įsigyti kreditai ir planai, sumos, datos, sąskaitos",
          "Mokėjimo kortelės duomenų negauname ir nesaugome, juos tvarko mokėjimo paslaugų teikėjas",
        ]} />
        <H3>Dokumentai ir apskaita</H3>
        <List items={[
          "Įkelti, el. paštu atsiųsti arba iš susietos debesijos saugyklos gauti dokumentai ir juose esanti informacija",
          "Išrašytos sąskaitos, pirkėjų, pardavėjų ir kitų partnerių duomenys",
          "Banko išrašai ir operacijos: mokėtojai, gavėjai, sąskaitų numeriai, mokėjimo paskirtys",
        ]} />
        <H3>Darbo užmokestis ir eSavitarna</H3>
        <List items={[
          "Darbuotojo vardas, pavardė, asmens kodas, gimimo data, kontaktai, banko sąskaita",
          "Darbo sutartys, darbo laikas, atlyginimas, mokesčiai, išskaitos, prašymai ir deklaracijos",
          "Duomenys apie ligos ir kitus nedarbingumo laikotarpius, dalyvumo lygį ir vaikus, kai jų reikia mokesčiams, atostogoms ar garantijoms apskaičiuoti",
          "eSavitarnos prisijungimo duomenys, sesijos IP adresas ir naršyklė",
        ]} />
        <H3>Naudojimosi duomenys</H3>
        <List items={[
          "IP adresas, naršyklė, įrenginys, prisijungimo laikas",
          "Veiksmai sistemoje, klaidų pranešimai, slapukų duomenys",
        ]} />
        <P>
          Dažniausiai duomenis pateikiate jūs patys. Dalį gauname iš jūsų susietų paslaugų (pavyzdžiui, „Shopify“, „Google Drive“, „Dropbox“),
          jūsų darbdavio ar apskaitą tvarkančio asmens ir viešų registrų, pavyzdžiui, tikrindami PVM kodą VIES sistemoje.
        </P>
      </>
    ),
  },
  {
    id: "tikslai",
    title: "Kam ir kokiu pagrindu naudojame duomenis",
    body: (
      <>
        <Table
          label="Duomenų tvarkymo tikslai ir teisiniai pagrindai"
          head={["Tikslas", "Duomenys", "Teisinis pagrindas"]}
          rows={[
            ["Paskyros sukūrimas ir paslaugos teikimas", "Paskyros ir naudojimosi duomenys", "Sutarties vykdymas (BDAR 6 str. 1 d. b p.)"],
            ["Mokėjimai ir mūsų pačių apskaita", "Mokėjimų ir rekvizitų duomenys", "Sutarties vykdymas ir teisinė prievolė (BDAR 6 str. 1 d. b ir c p.)"],
            ["Pagalba klientams", "Kontaktai, susirašinėjimas, su klausimu susiję paskyros duomenys", "Sutarties vykdymas arba teisėtas interesas atsakyti į užklausą (BDAR 6 str. 1 d. b ir f p.)"],
            ["Saugumas, klaidų taisymas, piktnaudžiavimo prevencija", "IP adresas, veiksmų ir klaidų žurnalai", "Teisėtas interesas užtikrinti saugų paslaugos veikimą (BDAR 6 str. 1 d. f p.)"],
            ["Pranešimai apie paslaugą ir jos naujienas", "El. pašto adresas", "Sutarties vykdymas; naujienoms - teisėtas interesas informuoti esamus klientus arba sutikimas (BDAR 6 str. 1 d. b, f arba a p.)"],
            ["Lankomumo analizė ir reklama", "Analitiniai ir rinkodaros slapukai", "Jūsų sutikimas (BDAR 6 str. 1 d. a p.)"],
          ]}
        />
        <P>
          Kliento įkeltų dokumentų, darbuotojų ir pirkėjų duomenis tvarkome tik tam, kad suteiktume kliento pasirinktas funkcijas.
          Teisinį pagrindą šiems duomenims tvarkyti turi užtikrinti klientas kaip jų valdytojas.
        </P>
        <P>
          Naujienlaiškių galite atsisakyti bet kada, parašę <Mail />. Paskyrai sukurti būtinas el. paštas, sąskaitoms ir atlyginimams - teisės aktuose nurodyti rekvizitai.
          Jų nepateikus, atitinkama funkcija neveiks.
        </P>
        <P>Asmens duomenų neparduodame.</P>
      </>
    ),
  },
  {
    id: "di",
    title: "Dirbtinis intelektas",
    body: (
      <>
        <P>
          Dokumentams atpažinti ir duomenims iš jų ištraukti naudojame išorinių teikėjų dirbtinio intelekto paslaugas. Teikėjui perduodamas dokumento vaizdas
          arba tekstas ir užduočiai atlikti reikalinga informacija. Ne kiekvienas dokumentas siunčiamas kiekvienam teikėjui, pasirenkamas konkrečiai užduočiai tinkamas.
        </P>
        <List items={[
          "Savo dirbtinio intelekto modelių su jūsų dokumentais nemokome",
          "Duomenis teikėjams perduodame tik jūsų užsakytai funkcijai atlikti",
          "Rezultatas gali būti netikslus, todėl prieš naudodami apskaitoje jį patikrinkite",
          "Sprendimų, kurie žmogui sukeltų teisinių ar panašiai reikšmingų pasekmių, vien automatizuotai nepriimame",
        ]} />
      </>
    ),
  },
  {
    id: "gavejai",
    title: "Kam perduodame duomenis",
    body: (
      <>
        <P>Duomenis perduodame tik tiek, kiek reikia konkrečiai paslaugai. Tai, kad teikėjas yra sąraše, nereiškia, kad jis gauna visų klientų duomenis.</P>
        <Table
          label="Paslaugų teikėjai"
          head={["Teikėjas", "Paskirtis", "Tvarkymo vieta"]}
          rows={[
            ["Hetzner", "Serveriai ir atsarginės kopijos", "ES"],
            ["Google", "Teksto ir dokumentų atpažinimas, dirbtinis intelektas; sutikus - lankomumo analizė ir reklama", "ES ir JAV"],
            ["OpenAI", "Dirbtinis intelektas", "JAV"],
            ["Anthropic", "Dirbtinis intelektas", "JAV"],
            ["OpenRouter", "Prieiga prie dirbtinio intelekto modelių", "JAV ir pasirinkto modelio teikėjo šalis"],
            ["Stripe", "Mokėjimai ir prenumeratos", "ES ir JAV"],
            ["Montonio", "Mokėjimai", "ES"],
            ["Mailgun", "El. laiškų siuntimas", "ES ir JAV"],
            ["Meta", "Reklama ir jos rezultatų vertinimas, tik sutikus", "ES ir JAV"],
          ]}
        />
        <P>Jūsų nurodymu duomenis taip pat perduodame:</P>
        <List items={[
          "VMI ir „Sodrai“, kai iš „DokSkenas“ teikiate deklaracijas",
          "Jūsų pasirinktoms apskaitos programoms, mokėjimų, debesijos saugyklų ir el. prekybos paslaugoms, kurias susiejate su „DokSkenas“",
          "Jūsų sąskaitų gavėjams ir asmenims, su kuriais pasidalijate dokumento nuoroda",
        ]} />
        <P>Valstybės institucijoms ar kitiems asmenims duomenis atskleidžiame tik tada, kai to reikalauja teisės aktai arba tai būtina teisiniams reikalavimams pareikšti ar apginti.</P>
      </>
    ),
  },
  {
    id: "uz-es",
    title: "Duomenų perdavimas už ES ribų",
    body: (
      <>
        <P>
          Pagrindinė duomenų bazė, dokumentai ir atsarginės kopijos laikomi Europos Sąjungoje. Dalis 5 skyriuje nurodytų teikėjų duomenis gali tvarkyti JAV ar kitose šalyse.
          Tokiu atveju remiamės viena iš BDAR V skyriuje numatytų priemonių:
        </P>
        <List items={[
          "Europos Komisijos sprendimu dėl tinkamumo, įskaitant ES ir JAV duomenų privatumo sistemą, kai teikėjas joje dalyvauja",
          "Europos Komisijos patvirtintomis standartinėmis sutarčių sąlygomis",
        ]} />
        <P>Daugiau informacijos apie taikomas priemones gausite parašę <Mail />.</P>
      </>
    ),
  },
  {
    id: "saugojimas",
    title: "Kiek laiko saugome duomenis",
    body: (
      <>
        <Table
          label="Duomenų saugojimo terminai"
          head={["Duomenys", "Terminas"]}
          rows={[
            ["Skaitmenizavimui įkelti dokumentų failai", "Iki 18 mėnesių nuo skaitmenizavimo arba kol juos ištrinate"],
            ["Failų kopijos atpažinimo klaidoms tirti", "Iki 90 dienų, net jei pagrindinis failas ištrintas anksčiau"],
            ["Paskyros, apskaitos ir darbo užmokesčio duomenys", "Kol naudojatės paskyra; gavę prašymą ją panaikinti, ištriname per 30 dienų"],
            ["Mūsų gautų mokėjimų ir išrašytų sąskaitų duomenys", "Teisės aktų nustatytą apskaitos dokumentų terminą, paprastai 10 metų"],
            ["Susirašinėjimas", "Iki 2 metų nuo paskutinio pranešimo"],
            ["Saugumo ir klaidų žurnalai", "Iki 12 mėnesių, ilgiau - tik kol tiriamas konkretus incidentas"],
            ["Atsarginės kopijos", "Iki 30 dienų, po to perrašomos arba ištrinamos"],
          ]}
        />
        <P>
          Klientas pats atsako už savo apskaitos ir darbo užmokesčio dokumentų išsaugojimą įstatymų nustatytą laiką.
          Prieš naikindami paskyrą, juos atsisiųskite.
        </P>
      </>
    ),
  },
  {
    id: "saugumas",
    title: "Kaip saugome duomenis",
    body: (
      <>
        <List items={[
          "Ryšys su svetaine šifruojamas (HTTPS)",
          "Atsarginės kopijos daromos du kartus per dieną ir šifruojamos AES-256",
          "Slaptažodžiai saugomi tik negrįžtamai užkoduoti",
          "Prie serverio jungiamasi tik SSH raktu, prisijungimas slaptažodžiu išjungtas",
          "Prieigą prie klientų duomenų turi tik asmenys, kuriems ji būtina paslaugai prižiūrėti ar padėti klientui",
        ]} />
        <P>
          Įvykus asmens duomenų saugumo pažeidimui, dėl kurio gali kilti pavojus žmonių teisėms, apie jį pranešame Valstybinei duomenų apsaugos inspekcijai per 72 valandas nuo sužinojimo.
          Kai pavojus didelis, informuojame ir pačius žmones. Klientui, kurio vardu tvarkome duomenis, pranešame nepagrįstai nedelsdami.
        </P>
      </>
    ),
  },
  {
    id: "darbuotojams",
    title: "eSavitarnos naudotojams",
    body: (
      <>
        <P>
          Jei „eSavitarna“ (esavitarna.lt) naudojatės kaip darbuotojas, jūsų duomenų valdytojas yra darbdavys. Mes teikiame jam sistemą ir jūsų duomenis tvarkome jo pavedimu.
        </P>
        <P>
          Dėl duomenų ištaisymo, ištrynimo ar kitų teisių pirmiausia kreipkitės į darbdavį. Jei parašysite mums, prašymą persiųsime jam.
        </P>
      </>
    ),
  },
  {
    id: "shopify",
    title: "Shopify programėlė",
    body: (
      <>
        <P>Susiejus „Shopify“ parduotuvę, pagal pasirinktą laikotarpį nuskaitome užsakymus ir grąžinimus bei parengiame pardavimo sąskaitas.</P>
        <List items={[
          "Naudojame pirkėjo vardą ir pavardę arba įmonės pavadinimą, atsiskaitymo ir pristatymo adresą, PVM kodą, prekes, sumas ir apmokėjimo būseną",
          "Pirkėjo el. pašto ir telefono programėlė neprašo ir nesaugo, laiškų pirkėjams nesiunčia",
          "Pirkėjo PVM kodą galime patikrinti Europos Komisijos VIES sistemoje",
          "Duomenys naudojami tik sąskaitoms ir parduotuvės savininko apskaitai, ne reklamai ir ne pirkėjų profiliavimui",
          "Pašalinus programėlę, prieiga prie parduotuvės iš karto panaikinama",
          "Parengtos sąskaitos lieka parduotuvės savininko „DokSkenas“ paskyroje, kol jis jas ištrina arba panaikina paskyrą",
        ]} />
        <P>Pirkėjo duomenų valdytojas yra parduotuvės savininkas. Pirkėjai dėl savo teisių pirmiausia kreipiasi į parduotuvę, o mes padedame jai įvykdyti prašymą.</P>
      </>
    ),
  },
  {
    id: "google",
    title: "Google Drive duomenys",
    body: (
      <P>
        Susieję „Google Drive“, leidžiate „DokSkenas“ pasiekti jūsų pasirinktus aplankus ir iš jų gauti dokumentus skaitmenizuoti. Prieigą galite panaikinti „DokSkenas“ arba „Google“ paskyros nustatymuose.
        Iš „Google“ programavimo sąsajų gautą informaciją naudojame ir perduodame laikydamiesi{" "}
        <A href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</A>, įskaitant „Limited Use“ reikalavimus.
      </P>
    ),
  },
  {
    id: "slapukai",
    title: "Slapukai",
    body: (
      <>
        <Table
          label="Slapukų rūšys"
          head={["Rūšis", "Paskirtis", "Kada naudojami"]}
          rows={[
            ["Būtinieji", "Prisijungimas, saugumas, jūsų pasirinkimų įsiminimas", "Visada, be jų svetainė neveiktų"],
            ["Analitiniai", "Lankomumo statistika („Google Analytics“)", "Tik gavus sutikimą"],
            ["Rinkodaros", "Reklama ir jos rezultatai („Google“, „Meta“)", "Tik gavus sutikimą"],
          ]}
        />
        <P>Sutikimą galite atšaukti naršyklėje ištrynę šios svetainės slapukus ir duomenis. Kitą kartą apsilankius, pasirinkimo paklausime iš naujo.</P>
      </>
    ),
  },
  {
    id: "teises",
    title: "Jūsų teisės",
    body: (
      <>
        <P>Pagal BDAR turite teisę:</P>
        <List items={[
          "Sužinoti, ar tvarkome jūsų duomenis, ir gauti jų kopiją",
          "Ištaisyti netikslius ar papildyti neišsamius duomenis",
          "Prašyti ištrinti duomenis arba apriboti jų tvarkymą",
          "Gauti savo pateiktus duomenis įprastu kompiuterio skaitomu formatu ir perkelti juos kitam teikėjui",
          "Nesutikti su tvarkymu, kuris grindžiamas teisėtu interesu, ir bet kada - su tiesiogine rinkodara",
          "Bet kada atšaukti sutikimą; tai neturi įtakos iki atšaukimo atlikto tvarkymo teisėtumui",
        ]} />
        <P>
          Rašykite <Mail />. Atsakysime per vieną mėnesį. Sudėtingais atvejais šį terminą galime pratęsti dar dviem mėnesiais ir apie tai pranešime.
          Kad duomenų neatskleistume pašaliniam asmeniui, galime paprašyti patvirtinti tapatybę. Prašymą nagrinėjame nemokamai.
        </P>
        <P>
          Jei manote, kad jūsų teisės pažeistos, galite pateikti skundą Valstybinei duomenų apsaugos inspekcijai:
          L. Sapiegos g. 17, 10312 Vilnius, <A href="mailto:ada@ada.lt">ada@ada.lt</A>, <A href="https://vdai.lrv.lt/">vdai.lrv.lt</A>.
          Taip pat galite kreiptis į teismą.
        </P>
      </>
    ),
  },
  {
    id: "vaikai",
    title: "Vaikų duomenys",
    body: (
      <P>
        Paslauga skirta verslui ir pilnamečiams asmenims. Vaikų duomenis tvarkome tik tada, kai darbdavys ar darbuotojas juos pateikia darbo užmokesčiui, atostogoms ar garantijoms apskaičiuoti.
      </P>
    ),
  },
  {
    id: "pakeitimai",
    title: "Politikos pakeitimai",
    body: (
      <P>
        Pasikeitus paslaugai ar teisės aktams, šią politiką atnaujinsime ir nurodysime naują datą. Apie esminius pakeitimus iš anksto pranešime el. paštu arba „DokSkenas“ sistemoje.
      </P>
    ),
  },
  {
    id: "shopify-en",
    title: "Shopify app: summary in English",
    lang: "en",
    body: (
      <>
        <P>
          The DokSkenas app for Shopify is provided by Denis Orlov, self-employed in Lithuania (individual activity certificate No. 1292165). It turns Shopify orders and refunds into sales invoices for the merchant's accounting.
        </P>
        <List items={[
          <><b>Data we use:</b> customer or company name, billing and shipping address, VAT number, order lines, amounts and payment status. The app does not request or store customer email addresses or phone numbers.</>,
          <><b>Purpose:</b> preparing invoices and accounting records for the merchant. We do not use customer data for advertising or profiling and we do not sell it.</>,
          <><b>Roles:</b> the merchant is the data controller and DokSkenas is the data processor under the <A to="/duomenu-tvarkymo-sutartis">Data Processing Agreement</A>.</>,
          <><b>Sharing:</b> data is hosted by Hetzner in the EU. A VAT number may be checked in the European Commission's VIES system.</>,
          <><b>Retention:</b> uninstalling the app immediately removes its access to the store. Invoices stay in the merchant's DokSkenas account until the merchant deletes them or closes the account. After a closure request, data is deleted within 30 days and expires from encrypted backups within a further 30 days.</>,
          <><b>Requests:</b> to access, correct or delete data, write to <Mail />. We reply within one month.</>,
        ]} />
      </>
    ),
  },
];

const Privacy = () => (
  <LegalPage
    title="Privatumo politika"
    metaTitle="Privatumo politika - DokSkenas"
    description="Kokius asmens duomenis tvarko DokSkenas, kam jie naudojami, kam perduodami, kiek laiko saugomi ir kaip pasinaudoti savo teisėmis pagal BDAR."
    path="/privatumo-politika"
    updated="2026 m. gruodžio 28 d."
    updatedIso="2026-12-28"
    intro={(
      <P>
        Čia paaiškiname, kokius asmens duomenis tvarkome, kam jų reikia ir ką galite su jais daryti. Politika taikoma atlyginimoskaiciuokle.com, „DokSkenas“, „eSavitarnai“ ir „DokSkenas“ programėlei „Shopify“ platformoje.
        Duomenis tvarkome pagal Bendrąjį duomenų apsaugos reglamentą (ES) 2016/679 (BDAR) ir Lietuvos teisės aktus.
      </P>
    )}
    sections={sections}
  />
);

export default Privacy;
