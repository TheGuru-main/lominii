/* ==========================================================
   LOMINII LANDING – Particle Network (only)
========================================================== */

const canvas = document.getElementById('particleCanvas');
const ctx = canvas.getContext('2d');
let w, h;
const particles = [];
const PARTICLE_COUNT = 80;
const CONNECT_DIST = 120;
const MOUSE_DIST = 150;
let animationId;

function resize() {
  w = canvas.width = window.innerWidth;
  h = canvas.height = window.innerHeight;
}
window.addEventListener('resize', resize);
resize();

let mouse = { x: -1000, y: -1000 };
window.addEventListener('mousemove', e => { mouse.x = e.clientX; mouse.y = e.clientY; });
window.addEventListener('touchmove', e => { mouse.x = e.touches[0].clientX; mouse.y = e.touches[0].clientY; });
window.addEventListener('touchend', () => { mouse.x = -1000; mouse.y = -1000; });

for (let i = 0; i < PARTICLE_COUNT; i++) {
  particles.push({
    x: Math.random() * w, y: Math.random() * h,
    vx: (Math.random() - 0.5) * 0.5, vy: (Math.random() - 0.5) * 0.5,
    radius: Math.random() * 2 + 1.5
  });
}

function drawParticles() {
  ctx.clearRect(0, 0, w, h);
  for (let p of particles) {
    p.x += p.vx; p.y += p.vy;
    if (p.x < 0 || p.x > w) p.vx *= -1;
    if (p.y < 0 || p.y > h) p.vy *= -1;
    ctx.beginPath(); ctx.arc(p.x, p.y, p.radius, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(59,130,246,0.7)'; ctx.fill();
  }
  for (let i = 0; i < particles.length; i++) {
    for (let j = i + 1; j < particles.length; j++) {
      const dx = particles[i].x - particles[j].x, dy = particles[i].y - particles[j].y;
      const dist = Math.sqrt(dx * dx + dy * dy);
      if (dist < CONNECT_DIST) {
        ctx.beginPath(); ctx.moveTo(particles[i].x, particles[i].y); ctx.lineTo(particles[j].x, particles[j].y);
        ctx.strokeStyle = `rgba(59,130,246,${0.15 * (1 - dist / CONNECT_DIST)})`; ctx.lineWidth = 0.6; ctx.stroke();
      }
    }
    const dx = particles[i].x - mouse.x, dy = particles[i].y - mouse.y;
    const dist = Math.sqrt(dx * dx + dy * dy);
    if (dist < MOUSE_DIST) {
      ctx.beginPath(); ctx.moveTo(particles[i].x, particles[i].y); ctx.lineTo(mouse.x, mouse.y);
      ctx.strokeStyle = `rgba(245,158,11,${0.5 * (1 - dist / MOUSE_DIST)})`; ctx.lineWidth = 1; ctx.stroke();
    }
  }
  animationId = requestAnimationFrame(drawParticles);
}

// Public helpers for common.js
function stopParticles() {
  if (animationId) cancelAnimationFrame(animationId);
  canvas.style.display = 'none';
}

function startParticles() {
  canvas.style.display = 'block';
  drawParticles();
}

// Start particles only for the landing page; authenticated sessions go to Search.
if (localStorage.getItem('lominii_token')) {
  stopParticles();
} else {
  startParticles();
}
/* Carousel + landing CTA bridges */
(function () {
  function wireCarousel(rootId) {
    const root = document.getElementById(rootId);
    if (!root) return;
    const track = root.querySelector(".land-track");
    if (!track) return;
    const step = () => Math.min(track.clientWidth * 0.85, 300);
    root.querySelector("[data-carousel-prev]")?.addEventListener("click", () => {
      track.scrollBy({ left: -step(), behavior: "smooth" });
    });
    root.querySelector("[data-carousel-next]")?.addEventListener("click", () => {
      track.scrollBy({ left: step(), behavior: "smooth" });
    });
  }
  wireCarousel("benefitsCarousel");
  wireCarousel("futureCarousel");

  // Bottom CTAs reuse existing handlers
  document.getElementById("btnExploreBottom")?.addEventListener("click", () => {
    document.getElementById("btnExplore")?.click();
  });
  document.getElementById("btnSignupBottom")?.addEventListener("click", () => {
    document.getElementById("btnSignup")?.click();
  });
  document.getElementById("btnLandingSignupHint")?.addEventListener("click", () => {
    document.getElementById("btnSignup")?.click();
  });
})();
