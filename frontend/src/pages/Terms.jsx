import LegalPage, { A, H3, List, P } from "../components/LegalPage";

const EMAIL = "dokskenas@atlyginimoskaiciuokle.com";
const Mail = () => <A href={`mailto:${EMAIL}`}>{EMAIL}</A>;

const sections = [
  {
    id: "salys",
    title: "Paslaugos teikėjas ir sutartis",
    body: (
      <>
        <P>
          „DokSkenas“ paslaugą teikia Denis Orlov, vykdantis individualią veiklą pagal pažymą Nr. 1292165
          (toliau - „DokSkenas“ arba „mes“). Susisiekti galite el. paštu <Mail />.
        </P>
        <P>
          Registruodamiesi arba naudodamiesi paslauga, sutinkate su šiomis taisyklėmis. Jei veikiate įmonės ar kito asmens vardu, patvirtinate, kad turite tam teisę.
          Taisyklės taikomos „DokSkenas“ sistemai, „eSavitarnai“, „Shopify“ programėlei ir svetainės atlyginimoskaiciuokle.com įrankiams.
        </P>
        <P>
          Asmens duomenų tvarkymą aprašo <A to="/privatumo-politika">Privatumo politika</A>. Kai duomenis tvarkome jūsų vardu, taikoma{" "}
          <A to="/duomenu-tvarkymo-sutartis">Duomenų tvarkymo sutartis</A>, kuri yra šių taisyklių dalis.
        </P>
      </>
    ),
  },
  {
    id: "paslauga",
    title: "Ką apima paslauga",
    body: (
      <>
        <P>Priklausomai nuo pasirinktų funkcijų ir plano, „DokSkenas“ leidžia:</P>
        <List items={[
          "Skaitmenizuoti sąskaitas ir kitus dokumentus, juos tikrinti ir eksportuoti į apskaitos programas",
          "Išrašyti sąskaitas, jas siųsti ir priimti apmokėjimus",
          "Tvarkyti apskaitą, banko operacijas ir darbo užmokestį",
          "Rengti deklaracijas ir teikti jas VMI bei „Sodrai“",
          "Suteikti darbuotojams prieigą prie „eSavitarnos“",
          "Susieti kitas paslaugas, pavyzdžiui, el. parduotuvę ar debesijos saugyklą",
        ]} />
        <P>
          „DokSkenas“ yra programinė įranga. Mes neteikiame buhalterinės apskaitos, mokesčių ar teisinių konsultacijų ir neperimame jūsų pareigų VMI, „Sodrai“, darbuotojams ar kitiems asmenims.
        </P>
      </>
    ),
  },
  {
    id: "paskyra",
    title: "Paskyra",
    body: (
      <>
        <P>Paslauga skirta verslui, individualią ar kitą profesinę veiklą vykdantiems ir pilnamečiams asmenims.</P>
        <List items={[
          "Nurodykite teisingus duomenis ir juos atnaujinkite, kai pasikeičia",
          "Saugokite slaptažodį ir neperduokite prisijungimo duomenų kitiems asmenims",
          <>Pastebėję neteisėtą prisijungimą, pakeiskite slaptažodį ir nedelsdami parašykite <Mail /></>,
        ]} />
        <P>Už veiksmus, atliktus prisijungus prie jūsų paskyros, atsakote jūs, nebent jie įvyko dėl mūsų kaltės.</P>
      </>
    ),
  },
  {
    id: "kainos",
    title: "Kainos, kreditai ir planai",
    body: (
      <>
        <P>Galiojančias kainas, planų sąlygas ir nemokamo naudojimo ribas nurodome svetainėje arba sistemoje prieš apmokėjimą.</P>
        <H3>Kreditai</H3>
        <List items={[
          "Už skaitmenizavimą ir kai kurias kitas funkcijas mokama kreditais. Reikalingą jų kiekį matote prieš atlikdami veiksmą arba kainyne",
          "Kreditai naudojami tik „DokSkenas“ sistemoje, jie nėra elektroniniai pinigai ir negali būti perleisti kitai paskyrai be mūsų sutikimo",
          "Jei dėl mūsų sistemos klaidos kreditai nuskaičiuoti, o paslauga nesuteikta, juos grąžiname į paskyrą",
        ]} />
        <H3>Planai</H3>
        <List items={[
          "Mokamas planas galioja konkrečiai įmonei ir automatiškai pratęsiamas pasirinktam laikotarpiui, kol jį atšaukiate",
          "Darbo užmokesčio plano kaina priklauso nuo aktyvių darbuotojų skaičiaus",
          "Atšaukus planą, juo galite naudotis iki apmokėto laikotarpio pabaigos. Toliau mokestis nebeskaičiuojamas",
          "Nepavykus nuskaityti mokėjimo, mokamas funkcijas galime apriboti, kol sąskaita bus apmokėta",
        ]} />
        <H3>Bandomasis laikotarpis</H3>
        <P>
          Jo trukmę nurodome prieš pradedant. Bandomasis laikotarpis suteikiamas vieną kartą. Jam pasibaigus, mokamos funkcijos išjungiamos, jei nepasirenkate mokamo plano.
        </P>
      </>
    ),
  },
  {
    id: "grazinimas",
    title: "Pinigų grąžinimas",
    body: (
      <>
        <P>
          Verslo klientams už nepanaudotus kreditus ir prasidėjusį plano laikotarpį pinigų negrąžiname. Tai taikoma ir tada, kai pasirinktas per didelis kreditų kiekis.
        </P>
        <P>Pinigus grąžiname, jei:</P>
        <List items={[
          "Dėl techninės klaidos už tą patį pirkimą sumokėjote du kartus",
          "Apmokėtos paslaugos nesuteikėme dėl savo kaltės ir trūkumo nepašalinome per protingą laiką",
          "Tai privaloma pagal teisės aktus",
        ]} />
        <P>
          Jei perkate kaip vartotojas, ne verslo ar profesijos tikslais, išsaugote visas įstatymų suteikiamas teises, įskaitant teisę per 14 dienų atsisakyti nuotolinės sutarties, kai ji taikoma.
          Jei prašėte paslaugą pradėti teikti iš karto, gali reikėti apmokėti iki atsisakymo suteiktą jos dalį.
        </P>
        <P>Dėl grąžinimo rašykite <Mail /> ir nurodykite paskyros el. paštą bei mokėjimo datą.</P>
      </>
    ),
  },
  {
    id: "pareigos",
    title: "Kaip naudotis paslauga",
    body: (
      <>
        <P>Naudodamiesi „DokSkenas“, įsipareigojate:</P>
        <List items={[
          "Kelti tik teisėtai gautus dokumentus ir duomenis, kuriuos turite teisę tvarkyti",
          "Nenaudoti paslaugos sukčiavimui, netikriems dokumentams ar kitai neteisėtai veiklai",
          "Nebandyti pasiekti kitų klientų duomenų, apeiti apribojimų, trikdyti sistemos ar skleisti kenkėjiškų programų",
          "Be mūsų rašytinio sutikimo automatizuotai nekopijuoti sistemos ir jos neperparduoti",
        ]} />
        <P>Apskaitos paslaugų teikėjai gali naudoti „DokSkenas“ savo klientų apskaitai tvarkyti.</P>
      </>
    ),
  },
  {
    id: "rezultatai",
    title: "Rezultatų tikrinimas",
    body: (
      <>
        <P>
          Dokumentams atpažinti ir kai kuriems pasiūlymams rengti naudojame dirbtinį intelektą. Jis gali suklysti, todėl visiško tikslumo negarantuojame.
          Prieš naudodami, eksportuodami, siųsdami ar deklaruodami duomenis, patikrinkite juos:
        </P>
        <List items={[
          "Atpažintus rekvizitus, datas, sumas, PVM ir sąskaitų korespondencijas",
          "Išrašomų sąskaitų turinį, PVM tarifus ir numeraciją",
          "Darbo laiką, atlyginimus, mokesčius, išskaitas ir atostogų likučius",
          "Sugeneruotas darbo sutartis, darbo apmokėjimo sistemą ir kitus dokumentus",
        ]} />
        <H3>Deklaracijos</H3>
        <P>
          Už deklaracijų duomenis, pateikimą laiku ir pasirašymą atsakote jūs. Iš „DokSkenas“ išsiųsta deklaracija dar nereiškia, kad ji priimta. Jos būseną patikrinkite ir, jei reikia, deklaraciją pasirašykite VMI ar „Sodros“ sistemoje.
        </P>
      </>
    ),
  },
  {
    id: "duomenys",
    title: "Jūsų dokumentai ir duomenys",
    body: (
      <>
        <P>
          Jūsų įkelti ir sukurti duomenys priklauso jums. Mums leidžiate juos tvarkyti tik tiek, kiek reikia paslaugai teikti, prižiūrėti ir teisės aktams vykdyti.
        </P>
        <List items={[
          "Skaitmenizavimui įkelti failai saugomi iki 18 mėnesių, jei neištrinate jų anksčiau",
          "Dokumentus, kuriuos privalote saugoti ilgiau, atsisiųskite ir laikykite savo archyve",
          "Dokumento nuorodą turintis asmuo gali jį atidaryti, todėl nuorodas siųskite tik tiems, kam jos skirtos",
        ]} />
        <P>Kiti saugojimo terminai nurodyti <A to="/privatumo-politika#saugojimas">Privatumo politikoje</A>.</P>
      </>
    ),
  },
  {
    id: "integracijos",
    title: "Kitų teikėjų paslaugos",
    body: (
      <>
        <P>
          Susiedami „DokSkenas“ su apskaitos programa, banku, mokėjimų teikėju, „Shopify“, „Google Drive“, VMI, „Sodra“ ar kita sistema, leidžiate perduoti pasirinktai funkcijai reikalingus duomenis.
          Šioms sistemoms taikomos jų pačių sąlygos.
        </P>
        <P>
          Neatsakome už jų sutrikimus, pakeitimus ar sprendimus, kurių negalime kontroliuoti. Jei integracija nustoja veikti dėl kito teikėjo pakeitimų, ją atnaujinsime per protingą laiką arba pranešime, kad jos nebeteiksime.
        </P>
        <P>
          „Shopify“ programėlės diegimas nemokamas. Užsakymų ir grąžinimų importas apmokamas „DokSkenas“ kreditais, o jų kiekį matote prieš sinchronizavimą.
        </P>
      </>
    ),
  },
  {
    id: "skaiciuokles",
    title: "Skaičiuoklės ir nemokami įrankiai",
    body: (
      <>
        <P>
          Atlyginimo, mokesčių ir kitos skaičiuoklės, dokumentų generatoriai bei straipsniai yra informacinio pobūdžio. Juose naudojame skaičiuoklėje nurodyto laikotarpio tarifus ir įprastas taisykles, todėl rezultatas gali neatitikti jūsų individualios situacijos.
        </P>
        <P>Prieš priimdami svarbų finansinį ar teisinį sprendimą, rezultatą patikrinkite su buhalteriu, mokesčių konsultantu ar kitu specialistu.</P>
      </>
    ),
  },
  {
    id: "veikimas",
    title: "Paslaugos veikimas ir pakeitimai",
    body: (
      <>
        <P>
          Siekiame, kad paslauga veiktų nepertraukiamai, tačiau galimi priežiūros darbai, gedimai ir kitų teikėjų sutrikimai. Apie planuojamus ilgesnius darbus stengiamės pranešti iš anksto. Svarbių terminų nepalikite paskutinei minutei.
        </P>
        <P>
          Funkcijas galime tobulinti, keisti ar nutraukti. Jei nutraukiame esminę mokamo plano funkciją ir jums tai netinka, galite atsisakyti plano ir atgauti už nepanaudotą laikotarpį sumokėtą dalį.
        </P>
      </>
    ),
  },
  {
    id: "teises",
    title: "Intelektinė nuosavybė",
    body: (
      <P>
        „DokSkenas“ programinė įranga, dizainas, pavadinimas ir svetainės turinys priklauso mums arba mūsų licencijų davėjams. Suteikiame teisę paslauga naudotis pagal jos paskirtį, kol galioja jūsų paskyra. Savo dokumentus, ataskaitas ir eksportuotus failus galite naudoti be laiko apribojimų.
      </P>
    ),
  },
  {
    id: "atsakomybe",
    title: "Atsakomybė",
    body: (
      <>
        <P>
          Kiek leidžia teisės aktai, verslo klientams atsakome tik už tiesioginius nuostolius, patirtus dėl mūsų kaltės. Bendra atsakomybės suma neviršija to, ką klientas mums sumokėjo per 12 mėnesių iki žalos atsiradimo.
        </P>
        <P>Neatsakome už nuostolius, atsiradusius dėl:</P>
        <List items={[
          "Neteisingų ar neišsamių kliento duomenų ir nepatikrintų rezultatų",
          "Praleistų deklaravimo ar mokėjimo terminų, kai jais turėjo pasirūpinti klientas",
          "Kitų teikėjų veiklos ar aplinkybių, kurių negalėjome kontroliuoti",
          "Šių taisyklių pažeidimo",
        ]} />
        <P>
          Šie apribojimai netaikomi tyčiai, dideliam neatsargumui, žalai sveikatai ar gyvybei ir kitais atvejais, kai atsakomybės riboti negalima. Jie nemažina vartotojams įstatymų suteikiamų teisių ir žmonių teisių pagal BDAR.
        </P>
      </>
    ),
  },
  {
    id: "nutraukimas",
    title: "Paskyros apribojimas ir panaikinimas",
    body: (
      <>
        <P>
          Naudotis paslauga galite nustoti bet kada. Kad panaikintume paskyrą, parašykite <Mail /> iš jos el. pašto. Prieš tai atsisiųskite reikalingus duomenis ir atšaukite planą.
        </P>
        <P>
          Paskyrą galime apriboti arba panaikinti, jei iš esmės pažeidžiate taisykles, nemokate už paslaugą ar keliate grėsmę sistemai bei kitiems klientams. Pirmiausia pranešime apie pažeidimą ir duosime laiko jį ištaisyti, nebent reikia veikti nedelsiant arba to reikalauja teisės aktai.
          Jei nėra teisinių ar saugumo kliūčių, suteiksime galimybę atsisiųsti duomenis.
        </P>
      </>
    ),
  },
  {
    id: "pakeitimai",
    title: "Taisyklių ir kainų keitimas",
    body: (
      <P>
        Apie esminius taisyklių ar planų kainų pakeitimus pranešime el. paštu arba sistemoje bent prieš 14 dienų. Nauja kaina netaikoma jau apmokėtam laikotarpiui. Jei su pakeitimais nesutinkate, galite atšaukti planą ir nustoti naudotis paslauga iki jų įsigaliojimo.
        Pakeitimus, kurių skubiai reikalauja teisės aktai ar saugumas, galime taikyti anksčiau.
      </P>
    ),
  },
  {
    id: "gincai",
    title: "Taikoma teisė ir ginčai",
    body: (
      <>
        <P>
          Taisyklėms taikoma Lietuvos Respublikos teisė. Kilus klausimui, pirmiausia parašykite <Mail />. Į pretenziją atsakysime per 14 dienų. Nepavykus susitarti, ginčas sprendžiamas Lietuvos Respublikos teismuose.
        </P>
        <P>
          Vartotojai taip pat gali kreiptis į Valstybinę vartotojų teisių apsaugos tarnybą (<A href="https://www.vvtat.lt/">vvtat.lt</A>).
        </P>
        <P>Jei kuri nors taisyklių nuostata negalioja, kitos lieka galioti.</P>
      </>
    ),
  },
];

const Terms = () => (
  <LegalPage
    title="Naudojimo taisyklės"
    metaTitle="Naudojimo taisyklės - DokSkenas"
    description="DokSkenas naudojimo taisyklės: paskyra, kreditai ir planai, pinigų grąžinimas, rezultatų tikrinimas, atsakomybė ir ginčų sprendimas."
    path="/naudojimo-taisykles"
    updated="2026 m. gruodžio 28 d."
    updatedIso="2026-12-28"
    intro={(
      <P>
        Šios taisyklės nustato, kaip galima naudotis „DokSkenas“ ir svetainės įrankiais, už ką atsakome mes ir ką turi pasitikrinti klientas.
      </P>
    )}
    sections={sections}
  />
);

export default Terms;
