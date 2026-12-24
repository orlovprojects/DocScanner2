// Kalėdinė eglutė su fejerverkais šalia logotipo.
// Rodoma tik gruodžio 1 d. - sausio 6 d., vėliau dingsta pati.
// Visai pašalinti: ištrinti šį failą ir dvi HeaderChristmas eilutes Header.jsx faile.

const isSeason = () => {
  const now = new Date();
  return now.getMonth() === 11 || (now.getMonth() === 0 && now.getDate() <= 6);
};

const RAYS = [0, 45, 90, 135, 180, 225, 270, 315];

const BURSTS = [
  { left: 40, top: 2, size: 30, color: "#e3222a", delay: "0.4s" },
  { left: 66, top: 16, size: 24, color: "#e8a242", delay: "1.5s" },
  { left: 60, top: -4, size: 20, color: "#138368", delay: "2.5s" },
];

const LIGHTS = [
  { x: 15.5, y: 14, color: "#ffd34d" },
  { x: 20.5, y: 19, color: "#ff5a5f" },
  { x: 13, y: 23.5, color: "#ffffff" },
  { x: 22, y: 28.5, color: "#ffd34d" },
  { x: 15, y: 31, color: "#ff5a5f" },
  { x: 9.5, y: 32.5, color: "#ffffff" },
];

// Tik transform ir opacity; po ~35 s fejerverkai sustoja, kad netrukdytų dirbti.
const css = `
.hx{position:relative;flex:none;width:92px;height:44px;pointer-events:none}
.hx-tree{position:absolute;left:0;top:0;width:36px;height:44px}
.hx-burst{position:absolute;opacity:0;animation:hx-burst 3.5s ease-out 10}
.hx-light{animation:hx-light 1.8s ease-in-out 20 alternate}
.hx-light:nth-of-type(even){animation-delay:-.9s}
@keyframes hx-burst{0%{opacity:0;transform:scale(.1)}6%{opacity:1}26%{opacity:1;transform:scale(1)}42%,100%{opacity:0;transform:scale(1.12) translateY(3px)}}
@keyframes hx-light{from{opacity:.35}to{opacity:1}}
@media(min-width:601px) and (max-width:1099px){.hx{width:36px}.hx-burst{display:none}}
@media(prefers-reduced-motion:reduce){.hx-burst,.hx-light{animation:none}}
`;

export default function HeaderChristmas() {
  if (!isSeason()) return null;
  return (
    <span className="hx" aria-hidden="true">
      <style>{css}</style>
      <svg className="hx-tree" viewBox="0 0 36 44">
        <path d="M15.5 36h5v6h-5z" fill="#8a5a3c" />
        <path d="M18 5 26 17h-4l7 9h-4l8 11H3l8-11H7l7-9h-4z" fill="#138368" />
        <path d="M18 5 26 17h-4l7 9h-4l8 11H18z" fill="#0f6b54" />
        <path d="m18 1 1.5 3 3.3.5-2.4 2.3.6 3.3-3-1.6-3 1.6.6-3.3-2.4-2.3 3.3-.5z" fill="#f2b632" />
        {LIGHTS.map(({ x, y, color }) => (
          <circle className="hx-light" key={`${x}-${y}`} cx={x} cy={y} r="1.5" fill={color} />
        ))}
      </svg>
      {BURSTS.map(({ left, top, size, color, delay }) => (
        <svg key={color} className="hx-burst" viewBox="-15 -15 30 30" width={size} height={size}
          style={{ left, top, animationDelay: delay }}>
          {RAYS.map((angle) => (
            <g key={angle} transform={`rotate(${angle})`} stroke={color} fill={color}>
              <path d="M0-5.5V-10" strokeWidth="1.8" strokeLinecap="round" />
              <circle cy="-13.2" r="1.2" stroke="none" />
            </g>
          ))}
        </svg>
      ))}
    </span>
  );
}
