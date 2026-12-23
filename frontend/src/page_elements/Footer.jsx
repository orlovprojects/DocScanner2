import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import MailIcon from '@mui/icons-material/Mail';

// Add a [label, path] pair when a new page goes live.
const groups = [
  ['Funkcijos', [
    ['Darbo užmokesčio apskaita', '/darbo-uzmokescio-apskaita'],
    ['Sąskaitų skaitmenizavimas', '/saskaitu-skaitmenizavimas-dokskenas'],
    ['Sąskaitų išrašymas', '/saskaitu-israsymas'],
  ]],
  ['Informacija', [
    ['Apie mus','/apie-mus'], ['Naudojimo gidas','/naudojimo-gidas'],
    ['Tinklaraštis','/tinklarastis'], ['Buhalterinė apskaita','/buhalterine-apskaita'],
  ]],
  ['Integracijos', [
    ['Rivilė','/rivile'], ['Finvalda','/finvalda'], ['Site.pro','/site-pro'],
    ['Centas','/centas'], ['Agnum','/agnum'], ['Debetas','/debetas'],
    ['Pragma','/pragma'], ['Apskaita5','/apskaita5'], ['APSA','/apsa'],
  ]],
  ['Įrankiai', [
    ['DAS generatorius','/tinklarastis/darbo-apmokeimo-sistemos-das-dokumento-generatorius'],
    ['Atlyginimo skaičiuoklė','/'],
    ['IV skaičiuoklė','/individualios-veiklos-skaiciuokle'],
    ['MB skaičiuoklė','/mazosios-bendrijos-skaiciuokle'],
    ['GPM skaičiuoklė','/gpm-skaiciuokle'],
    ['PVM skaičiuoklė','/pvm-skaiciuokle'],
    ['Suma žodžiais','/suma-zodziais'],
  ]],
];

const social = [
 ['Facebook','https://www.facebook.com/dokskenas/',<path d="M22 12a10 10 0 1 0-11.56 9.88v-7H7.9V12h2.54V9.8c0-2.5 1.49-3.89 3.78-3.89 1.09 0 2.24.2 2.24.2v2.46h-1.27c-1.24 0-1.63.77-1.63 1.56V12h2.78l-.44 2.88h-2.34v7A10 10 0 0 0 22 12"/>],
 ['Instagram','https://www.instagram.com/dokskenas/',<><g stroke="currentColor" fill="none" strokeWidth="2"><rect x="3" y="3" width="18" height="18" rx="5.3"/><circle cx="12" cy="12" r="4.25"/></g><circle cx="17.6" cy="6.5" r="1.25"/></>],
 ['YouTube','https://www.youtube.com/@dokskenas/',<path fillRule="evenodd" d="M12 4.4c-9.9 0-10.9 0-10.9 7.6s1 7.6 10.9 7.6 10.9 0 10.9-7.6S21.9 4.4 12 4.4ZM10 8.6v6.8l6-3.4Z"/>],
 ['TikTok','https://www.tiktok.com/@dokskenas',<path d="M13.1 2h3.5a5.6 5.6 0 0 0 5.1 5.2v3.6a9 9 0 0 1-5.1-1.7v6.6a6.6 6.6 0 1 1-7.5-6.5v3.7a2.94 2.94 0 1 0 4 2.8Z"/>],
];

const css = `
@font-face{font-family:Inter;font-weight:100 900;font-display:swap;src:url("/fonts/inter-latin-ext.woff2") format("woff2");unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}
@font-face{font-family:Inter;font-weight:100 900;font-display:swap;src:url("/fonts/inter-latin.woff2") format("woff2");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
@font-face{font-family:"Bebas Neue";font-weight:400;font-display:swap;src:url("/fonts/bebas-neue.woff2") format("woff2")}
.dsf{--ink:#212224;--muted:#45474a;--line:#d5d6d5;--red:#e3222a;background:#f3f3f1;color:var(--ink);font:400 15px/1.5 Inter,Arial,sans-serif;letter-spacing:-.014em;text-align:left;margin-top:48px}
.dsf *{box-sizing:border-box}
.dsf a{color:inherit;text-decoration:none}
.dsf a:hover,.dsf .df-more:hover{color:var(--red)}
.dsf :is(a,summary,button):focus-visible{outline:2px solid var(--red);outline-offset:3px}
.dsf .df-inner{width:88%;max-width:1340px;margin:auto}
.dsf :is(.df-identity,.df-brand,.df-bottom,.df-social,.df-contact,.df-legal,.df-more){display:flex;align-items:center}
.dsf .df-identity{justify-content:space-between;padding:clamp(46px,4.7vw,80px) 0;border-bottom:1px solid var(--line)}
.dsf .df-brand{color:#111214;font-size:clamp(27px,2.25vw,36px);letter-spacing:-.048em;font-weight:420;gap:9px;line-height:1}
.dsf .df-brand svg{width:clamp(52px,4.25vw,70px);height:auto}
.dsf .df-brand b{font-weight:725}
.dsf .df-description{font-size:clamp(21px,1.82vw,30px);letter-spacing:-.045em;font-weight:490}
.dsf .df-description span{color:#ee4043}
.dsf .df-grid{display:grid;grid-template-columns:1fr max-content;gap:3vw;padding:clamp(40px,3.8vw,64px) 0 clamp(58px,5vw,86px)}
.dsf .df-nav{display:grid;grid-template-columns:1.34fr 1fr .86fr 1.04fr;gap:2.4vw}
.dsf details,.dsf ul,.dsf li,.dsf summary{padding:0;margin:0;list-style:none;border:none}
.dsf summary{font-weight:590;letter-spacing:-.025em;font-size:16px;line-height:24px}
.dsf summary::-webkit-details-marker{display:none}
.dsf ul{margin-top:8px;color:var(--muted)}
.dsf li a{display:inline-block;padding:6px 0}
.dsf .df-more{cursor:pointer;background:none;padding:6px 0 0;font:inherit;letter-spacing:inherit;font-weight:500;gap:9px;border:none;color:var(--ink)}
.dsf .df-more span{font-size:19px;font-weight:350;line-height:1}
.dsf .df-side{display:flex;flex-direction:column;justify-content:space-between;align-items:flex-end}
.dsf .df-social{margin:-7px -7px 0 0;gap:6px;color:#56585a}
.dsf .df-social a{display:grid;place-items:center;width:44px;height:44px}
.dsf .df-social svg{width:22px;height:22px}
.dsf .df-contact{font-weight:515;gap:9px;border-bottom:1px solid #939598;padding:0 0 5px}
.dsf .df-bottom{--line:#56342c30;justify-content:space-between;border-top:1px solid var(--line);font-size:13px;color:#504442;gap:16px;padding:24px 0 32px;flex-wrap:wrap}
.dsf .df-bottom a{padding:6px 0}
.dsf .df-legal{gap:26px}
.dsf .df-year a{margin-left:7px;text-decoration:underline;text-underline-offset:3px}
@media(min-width:761px){.dsf summary{pointer-events:none}}
@media(max-width:1140px){.dsf .df-grid{grid-template-columns:1fr;gap:36px;padding:38px 0}.dsf .df-side{flex-direction:row;align-items:center}.dsf .df-social{margin:0 0 0 -7px}}
@media(min-width:761px) and (max-width:930px){.dsf .df-nav{grid-template-columns:1.2fr 1fr;gap:34px}}
@media(max-width:760px){
.dsf .df-inner{width:calc(100% - 44px)}
.dsf .df-identity{padding:34px 0 28px;align-items:flex-start;flex-direction:column;gap:14px}
.dsf .df-brand{font-size:24px;gap:6px}
.dsf .df-brand svg{width:46px}
.dsf .df-description{font-size:18px;font-weight:450}
.dsf .df-grid{padding:0 0 20px;gap:20px}
.dsf .df-nav{display:block}
.dsf details{border-bottom:1px solid var(--line)}
.dsf summary{display:flex;align-items:center;justify-content:space-between;min-height:55px;cursor:pointer;font-size:15px}
.dsf summary:after{content:'';width:8px;height:8px;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:rotate(45deg);margin:0 5px 4px 0}
.dsf details[open] summary:after{transform:rotate(225deg);margin-top:9px}
.dsf ul{margin:-4px 0 12px}
.dsf li a,.dsf .df-more{padding:10px 0}
.dsf .df-more{margin:-10px 0 12px}
.dsf .df-social{gap:0}
.dsf .df-contact{gap:7px;font-size:14px}
.dsf .df-bottom{flex-direction:column;align-items:flex-start;gap:9px;padding:22px 0 28px}
.dsf .df-copy{order:3}
.dsf .df-legal{gap:15px;flex-wrap:wrap}
}

body .dsf{margin:0;overflow:clip}
body .dsf .df-description{font:normal 400 clamp(32px,3.05vw,56px)/1.16 "Bebas Neue",Georgia,serif;letter-spacing:-.046em}
body .dsf .df-brand{font-size:clamp(23px,1.8vw,30px);gap:7px}
body .dsf .df-brand svg{width:clamp(42px,3.3vw,54px)}
body .dsf .df-bottom{border-top-color:rgba(38,40,44,.13);padding-block:26px;color:#24262a}
body .dsf{background:linear-gradient(to top,#f9e4e4,#f0f0f0 62%)}
@media(max-width:760px){body .dsf .df-brand{font-size:20px;gap:5px}body .dsf .df-brand svg{width:36px}body .dsf .df-description{font-size:clamp(18px,6.45vw,36px)}}
body .dsf .df-description{letter-spacing:0}
@media(max-width:760px){body .dsf .df-description{display:none}
body .dsf .df-identity{border:0;padding:30px 0 15px}
body .dsf .df-grid{gap:0;padding:0}
body .dsf .df-side{grid-row:1;border-bottom:1px solid var(--line);padding-bottom:15px}
body .dsf details:last-child{border-bottom:0}
body .dsf .df-contact{padding:9px 0 6px}
}

`;

export default function Footer({show2026Archive = false}) {
  const [expanded,setExpanded] = useState({});
  const [mobile, setMobile] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia('(max-width:760px)');
    const sync = () => setMobile(mq.matches);
    sync();
    mq.addEventListener('change',sync);
    return () => mq.removeEventListener('change',sync);
  }, []);
  return <footer className="dsf" lang="lt">
    <style>{css}</style>
    <div className="df-inner">
      <div className="df-head">
        <div className="df-identity">
          <Link className="df-brand" to="/" aria-label="DokSkenas – pradžia">
            <svg width="48" height="48" viewBox="0 0 74 74" fill="none" aria-hidden="true">
              <path d="M24 3H10a7 7 0 0 0-7 7v14M50 3h14a7 7 0 0 1 7 7v14M3 50v14a7 7 0 0 0 7 7h14m26 0h14a7 7 0 0 0 7-7V50" stroke="currentColor" strokeWidth="3.6"/>
              <path fill="#fa5455" d="M18 13q0-2 2-2h23l14 14v36q0 2-2 2H20q-2 0-2-2Z"/>
              <path d="M43 11v14h14Z" fill="#dc3438"/>
              <path d="M11 37H63" stroke="currentColor" strokeWidth="3.5"/>
              <text x="37" y="48" fill="white" textAnchor="middle" style={{font:'bold 11px Arial',letterSpacing:0}}>DOC</text>
            </svg><span>Dok<b>Skenas</b></span>
          </Link>
          <span className="df-description">Automatizuojame apskaitos rutiną<span>.</span></span>
        </div>

      </div>
      <div className="df-grid"><nav className="df-nav" aria-label="Svetainės nuorodos">
        {groups.map(([name,links])=><details key={name+mobile} open={!mobile || name==='Funkcijos'}>
          <summary tabIndex={mobile?0:-1} onClick={e=>{if(!mobile)e.preventDefault()}}>{name}</summary>
          <ul className={name==='Integracijos'?'df-pairs':name==='Įrankiai'?'df-tools':''}>
            {links.map(([label,path],idx)=><li key={path} hidden={!mobile && idx>=5 && !expanded[name]}><Link to={path}>{label}</Link></li>)}
          </ul>
          {!mobile && links.length>5 && <button className="df-more" type="button" aria-expanded={!!expanded[name]} onClick={()=>setExpanded(old=>({...old,[name]:!old[name]}))}>
            {expanded[name]?'Rodyti mažiau':name==='Integracijos'?'Visos integracijos':'Visi įrankiai'} <span aria-hidden="true">{expanded[name]?'−':'+'}</span>
          </button>}
        </details>)}
      </nav>
      <div className="df-side">
        <nav className="df-social" aria-label="Socialiniai tinklai">
          {social.map(([label,href,icon])=><a key={label} href={href} target="_blank" rel="noopener noreferrer" aria-label={label}><svg width="21" height="21" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">{icon}</svg></a>)}
        </nav>
        <Link to="/susisiekti" className="df-contact">Susisiekti <MailIcon aria-hidden="true" sx={{ fontSize: 19 }} /></Link>
      </div></div>
      <div className="df-bottom">
        <span className="df-copy">© {new Date().getFullYear()} DokSkenas. Visos teisės saugomos.</span>
        {show2026Archive && <span className="df-year">Atlyginimo skaičiuoklė<Link to="/2026">2026</Link></span>}
        <nav className="df-legal" aria-label="Teisinė informacija">
          <Link to="/privatumo-politika">Privatumo politika</Link>
          <Link to="/naudojimo-taisykles">Naudojimo taisyklės</Link>
        </nav>
      </div>
    </div>
  </footer>;
}

/*
Copyright © 2010 by Dharma Type.

This Font Software is licensed under the SIL Open Font License, Version 1.1.
This license is copied below, and is also available with a FAQ at:
http://scripts.sil.org/OFL


-----------------------------------------------------------
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007
-----------------------------------------------------------

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership
with others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The
fonts, including any derivative works, can be bundled, embedded,
redistributed and/or sold with any software provided that any reserved
names are not used by derivative works. The fonts and derivatives,
however, cannot be released under any other type of license. The
requirement for fonts to remain under this license does not apply
to any document created using the fonts or their derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright
Holder(s) under this license and clearly marked as such. This may
include source files, build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting,
or substituting -- in part or in whole -- any of the components of the
Original Version, by changing formats or by porting the Font Software to a
new environment. 

"Author" refers to any designer, engineer, programmer, technical
writer or other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining
a copy of the Font Software, to use, study, copy, merge, embed, modify,
redistribute, and sell modified and unmodified copies of the Font
Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components,
in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy
contains the above copyright notice and this license. These can be
included either as stand-alone text files, human-readable headers or
in the appropriate machine-readable metadata fields within text or
binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font
Name(s) unless explicit written permission is granted by the corresponding
Copyright Holder. This restriction only applies to the primary font name as
presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any
Modified Version, except to acknowledge the contribution(s) of the
Copyright Holder(s) and the Author(s) or with their explicit written
permission.

5) The Font Software, modified or unmodified, in part or in whole,
must be distributed entirely under this license, and must not be
distributed under any other license. The requirement for fonts to
remain under this license does not apply to any document created
using the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are
not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE
COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL
DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM
OTHER DEALINGS IN THE FONT SOFTWARE.

*/
