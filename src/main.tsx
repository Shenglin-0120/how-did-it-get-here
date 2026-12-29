import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import App from './App';
import { asset } from './lib/asset';

// Inject base-path-safe @font-face & panel texture rules so fonts and textures resolve
// cleanly on both root domains (/) and GitHub Pages subpaths (/how-did-it-get-here/).
const dynamicStyle = document.createElement('style');
dynamicStyle.textContent = `
@font-face {
  font-family: "Zpix";
  src: url("${asset('/fonts/zpix.ttf')}") format("truetype");
  font-weight: 400 700;
  font-style: normal;
  font-display: swap;
}
@font-face {
  font-family: "Cubic 11";
  src: url("${asset('/fonts/Cubic_11.woff2')}") format("woff2");
  font-weight: 400 700;
  font-style: normal;
  font-display: swap;
}
:root {
  --mc-deepslate-bricks: url("${asset('/mc-textures/deepslate_bricks.png')}");
}
`;
document.head.appendChild(dynamicStyle);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
