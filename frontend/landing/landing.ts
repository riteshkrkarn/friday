const mast = document.querySelector<HTMLElement>('.mast')!;
const menu = mast.querySelector<HTMLButtonElement>('.menu')!;
const navigation = document.querySelector<HTMLElement>('#navigation')!;

function setMenu(open: boolean) {
  menu.setAttribute('aria-expanded', String(open));
  mast.classList.toggle('open', open);
}

menu.addEventListener('click', event => {
  const open = !mast.classList.contains('open');
  setMenu(open);
  if (open && event.detail === 0) navigation.querySelector('a')?.focus();
});
navigation.addEventListener('click', () => setMenu(false));
document.addEventListener('click', event => {
  if (event.target instanceof Node && !mast.contains(event.target)) setMenu(false);
});
mast.addEventListener('focusout', event => {
  if (event.relatedTarget instanceof Node && !mast.contains(event.relatedTarget)) setMenu(false);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && mast.classList.contains('open')) {
    setMenu(false);
    menu.focus();
  }
});

const motion = document.querySelector<HTMLButtonElement>('.motion-toggle')!;
motion.addEventListener('click', () => {
  const paused = document.body.classList.toggle('paused');
  motion.title = paused ? 'Resume animation' : 'Pause animation';
  motion.setAttribute('aria-label', motion.title);
});

// The preview only switches between local examples. It never starts a chat.
const steps = Array.from(document.querySelectorAll<HTMLButtonElement>('[data-step]'));
const exchanges = document.querySelectorAll<HTMLElement>('.exchange');
const advance = document.querySelector<HTMLButtonElement>('#advance')!;
const progress = document.querySelector<HTMLElement>('#progress')!;
let current = 0;

function showStep(index: number) {
  current = index;
  steps.forEach((step, i) => {
    step.setAttribute('aria-pressed', String(i === index));
    exchanges[i].setAttribute('aria-hidden', String(i !== index));
  });
  progress.textContent = [index + 1, steps.length].map(n => String(n).padStart(2, '0')).join(' / ');
  advance.querySelector('span')!.textContent = index === steps.length - 1 ? 'Start over' : 'Next step';
}

steps.forEach((step, i) => step.addEventListener('click', () => showStep(i)));
advance.addEventListener('click', () => showStep((current + 1) % steps.length));
