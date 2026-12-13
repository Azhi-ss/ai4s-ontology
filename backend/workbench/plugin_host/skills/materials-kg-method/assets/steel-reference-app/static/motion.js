/* Local GSAP core only. Content stays visible if GSAP is unavailable. */
document.addEventListener('DOMContentLoaded',()=>{
 if(!window.gsap)return;
 const motion=gsap.matchMedia();
 motion.add('(prefers-reduced-motion: no-preference)',()=>{
  const targets=[...document.querySelectorAll('.welcome-hero,.workspace-bar,.page-heading,.import-layout,.stats,.library,.settings-group,.job-panel')];
  if(targets.length)gsap.from(targets,{y:16,autoAlpha:0,duration:.65,stagger:.065,ease:'power2.out',clearProps:'transform,opacity,visibility'});
  const enter=e=>{if(e.target.disabled)return;gsap.to(e.target,{y:-2,duration:.2,ease:'power2.out',overwrite:'auto'});};
  const leave=e=>gsap.to(e.target,{y:0,duration:.26,ease:'power2.out',overwrite:'auto',clearProps:'transform'});
  const buttons=[...document.querySelectorAll('button.primary,.brand-mark')];
  buttons.forEach(b=>{b.addEventListener('pointerenter',enter);b.addEventListener('pointerleave',leave);});
  const tabs=[...document.querySelectorAll('[data-tab]')];
  const reveal=e=>{
   const name=e.currentTarget.dataset.tab;
   requestAnimationFrame(()=>{
    const panel=document.querySelector('[data-panel="'+name+'"]');
    if(panel&&!panel.hidden)gsap.fromTo(panel,{y:6,autoAlpha:.5},{y:0,autoAlpha:1,duration:.25,ease:'power2.out',overwrite:'auto',clearProps:'transform,opacity,visibility'});
   });
  };
  tabs.forEach(t=>t.addEventListener('click',reveal));
  return()=>{buttons.forEach(b=>{b.removeEventListener('pointerenter',enter);b.removeEventListener('pointerleave',leave);gsap.killTweensOf(b);gsap.set(b,{clearProps:'transform'});});tabs.forEach(t=>t.removeEventListener('click',reveal));};
 });
 window.addEventListener('pagehide',()=>motion.revert(),{once:true});
});
