// AuraClipping: tot JavaScript-ul site-ului. Fără biblioteci; fiecare bucată pornește doar dacă
// pagina are elementul ei (data-*).
"use strict";

const $ = (sel, rad = document) => rad.querySelector(sel);
const $$ = (sel, rad = document) => [...rad.querySelectorAll(sel)];

async function cere(url, corp, metoda = "POST") {
  let r;
  try {
    r = await fetch(url, {
      method: metoda,
      headers: { "Content-Type": "application/json" },
      body: corp === undefined ? undefined : JSON.stringify(corp),
      credentials: "same-origin",
    });
  } catch (e) {
    return { ok: false, status: 0, date: { eroare: "Nu am putut contacta serverul. Verifică internetul și încearcă din nou." } };
  }
  let date = {};
  try { date = await r.json(); } catch (e) { /* răspuns gol */ }
  if (!r.ok && !date.eroare) date.eroare = "Ceva nu a mers (cod " + r.status + "). Încearcă din nou.";
  return { ok: r.ok, status: r.status, date };
}

function mesaj(form, text, tip = "eroare") {
  const m = $(".mesaj", form);
  if (!m) return;
  m.textContent = text || "";
  m.className = "mesaj" + (text ? " mesaj-" + tip : "");
}

function ocupat(btn, da) {
  if (!btn) return;
  btn.disabled = da;
  btn.setAttribute("aria-busy", da ? "true" : "false");
}

function eveniment(nume, detaliu) {
  fetch("/api/eveniment", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ nume, detaliu: detaliu || "" }), credentials: "same-origin", keepalive: true,
  }).catch(() => {});
}

// ---------- intrare: email -> cod ----------
$$("[data-intrare]").forEach((form) => {
  const pasEmail = $('[data-pas="email"]', form);
  const pasCod = $('[data-pas="cod"]', form);
  const email = $('input[name="email"]', form);
  const cod = $('input[name="cod"]', form);
  let emailTrimis = "";

  async function trimiteCod() {
    const btn = $("button[type=submit]", pasEmail);
    ocupat(btn, true);
    mesaj(form, "");
    const r = await cere("/api/cod", { email: email.value.trim() });
    ocupat(btn, false);
    if (!r.ok) { mesaj(form, r.date.eroare); email.focus(); return; }
    emailTrimis = email.value.trim();
    $("[data-email-afisat]", form).textContent = emailTrimis;
    pasEmail.hidden = true;
    pasCod.hidden = false;
    if (r.date.cod) {
      cod.value = r.date.cod;
      mesaj(form, "Previzualizare: am completat codul (pe site-ul adevărat vine pe email).", "ok");
    } else {
      mesaj(form, "Ți-am trimis codul. Verifică și dosarul Spam.", "ok");
    }
    cod.focus();
  }

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!pasCod.hidden) {
      const btn = $("button[type=submit]", pasCod);
      ocupat(btn, true);
      const r = await cere("/api/intra", { email: emailTrimis, cod: cod.value, urm: form.dataset.urm });
      if (!r.ok) { ocupat(btn, false); mesaj(form, r.date.eroare); cod.select(); return; }
      window.location.assign(r.date.urm || "/panou");
      return;
    }
    if (!email.value.trim() || !email.checkValidity()) {
      mesaj(form, "Scrie o adresă de email validă.");
      email.focus();
      return;
    }
    trimiteCod();
  });
  cod.addEventListener("input", () => {
    if (cod.value.replace(/\D/g, "").length === 6) form.requestSubmit();
  });
  $("[data-alt-email]", form).addEventListener("click", () => {
    pasCod.hidden = true; pasEmail.hidden = false; mesaj(form, ""); email.focus();
  });
  $("[data-retrimite]", form).addEventListener("click", () => {
    email.value = emailTrimis; pasCod.hidden = true; pasEmail.hidden = false; trimiteCod();
  });
});

// ---------- ieșire ----------
$$("[data-iesire]").forEach((b) => b.addEventListener("click", async () => {
  await cere("/api/iesi", {});
  window.location.assign("/");
}));

// ---------- portal abonament ----------
$$("[data-portal]").forEach((b) => b.addEventListener("click", async () => {
  ocupat(b, true);
  const r = await cere("/api/portal", {});
  if (r.ok) { window.location.assign(r.date.url); return; }
  ocupat(b, false);
  alert(r.date.eroare);
}));

// ---------- lucrare nouă (link sau fișier) ----------
const formNou = $("[data-lucrare-noua]");
if (formNou) {
  let sursa = "link";
  let fisierIncarcat = null;
  const inputFisier = $("#fisier", formNou);
  const zona = $("[data-zona-fisier]", formNou);
  const bara = $(".progres", zona);
  const stareFisier = $("[data-stare-fisier]", formNou);

  $$("[data-sursa]", formNou).forEach((b) => b.addEventListener("click", () => {
    sursa = b.dataset.sursa;
    $$("[data-sursa]", formNou).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    $('[data-camp="link"]', formNou).hidden = sursa !== "link";
    $('[data-camp="fisier"]', formNou).hidden = sursa !== "fisier";
    mesaj(formNou, "");
  }));

  function incarca(fisier) {
    return new Promise((rezolva) => {
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", "/api/incarca?nume=" + encodeURIComponent(fisier.name));
      xhr.upload.addEventListener("progress", (e) => {
        if (!e.lengthComputable) return;
        const pct = Math.round((100 * e.loaded) / e.total);
        $("span", bara).style.width = pct + "%";
        stareFisier.textContent = "Se încarcă: " + pct + "%";
      });
      xhr.addEventListener("load", () => {
        let d = {};
        try { d = JSON.parse(xhr.responseText); } catch (e) { /* gol */ }
        rezolva({ ok: xhr.status === 200, date: d, status: xhr.status });
      });
      xhr.addEventListener("error", () => rezolva({ ok: false, date: { eroare: "Încărcarea s-a întrerupt. Încearcă din nou." } }));
      bara.hidden = false;
      eveniment("upload_pornit");
      xhr.send(fisier);
    });
  }

  ["dragover", "dragenter"].forEach((t) => zona.addEventListener(t, (e) => { e.preventDefault(); zona.classList.add("peste"); }));
  ["dragleave", "drop"].forEach((t) => zona.addEventListener(t, () => zona.classList.remove("peste")));
  zona.addEventListener("drop", (e) => {
    e.preventDefault();
    if (e.dataTransfer.files.length) { inputFisier.files = e.dataTransfer.files; inputFisier.dispatchEvent(new Event("change")); }
  });
  inputFisier.addEventListener("change", () => {
    fisierIncarcat = null;
    const f = inputFisier.files[0];
    stareFisier.textContent = f ? f.name + " (" + (f.size / 1048576).toFixed(0) + " MB)" : "";
  });

  formNou.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = $("button[type=submit]", formNou);
    mesaj(formNou, "");
    const corp = {
      clipuri: Number($("#clipuri", formNou).value),
      durata: $("#durata", formNou).value,
      cerinta: $("#cerinta", formNou).value.trim(),
    };
    if (sursa === "link") {
      corp.link = $("#link", formNou).value.trim();
      if (!corp.link) { mesaj(formNou, "Lipește linkul videoului."); $("#link", formNou).focus(); return; }
    } else {
      const f = inputFisier.files[0];
      if (!f) { mesaj(formNou, "Alege un fișier video."); inputFisier.focus(); return; }
      ocupat(btn, true);
      if (!fisierIncarcat) {
        const r = await incarca(f);
        if (!r.ok) { ocupat(btn, false); mesaj(formNou, r.date.eroare || "Încărcarea a eșuat."); return; }
        fisierIncarcat = r.date.fisier;
      }
      corp.fisier = fisierIncarcat;
      corp.nume_fisier = f.name;
    }
    ocupat(btn, true);
    const r = await cere("/api/lucrari", corp);
    if (r.ok) { window.location.assign("/lucrare/" + r.date.id); return; }
    ocupat(btn, false);
    if (r.date.paywall) {
      mesaj(formNou, r.date.eroare);
      const m = $(".mesaj", formNou);
      const a = document.createElement("a");
      a.href = "/preturi"; a.textContent = " Vezi prețurile";
      m.appendChild(a);
    } else {
      mesaj(formNou, r.date.eroare);
    }
  });
}

// ---------- pagina lucrării: progres în timp real ----------
const zonaLucrare = $("[data-lucrare]");
if (zonaLucrare) {
  const id = zonaLucrare.dataset.lucrare;
  let stare = JSON.parse($("#date-lucrare").textContent);
  const activa = (s) => s === "in_coada" || s === "in_lucru";

  function arata(d) {
    const bara = $("[data-bara]", zonaLucrare);
    if (bara) {
      bara.style.width = d.progres + "%";
      bara.parentElement.setAttribute("aria-valuenow", d.progres);
    }
    $("[data-mesaj]", zonaLucrare).textContent = d.mesaj || "";
    $("[data-stare-text]", zonaLucrare).textContent = d.stare_text;
    const coada = $("[data-coada]", zonaLucrare);
    if (coada) {
      if (d.stare === "in_coada" && d.noduri === 0) coada.textContent = "Procesarea pornește când serverul de procesare e disponibil; lucrarea ta e salvată.";
      else if (d.stare === "in_coada" && d.inainte > 0) coada.textContent = d.inainte + " lucrări înaintea ta.";
      else coada.textContent = "";
    }
  }
  arata(stare);
  if (activa(stare.stare)) {
    const pas = async () => {
      const r = await cere("/api/lucrari/" + id, undefined, "GET");
      if (r.ok) {
        if (r.date.stare !== stare.stare) { window.location.reload(); return; }
        stare = r.date;
        arata(stare);
      }
      setTimeout(pas, document.hidden ? 15000 : 3000);
    };
    setTimeout(pas, 3000);
  }
}

$$("[data-anuleaza]").forEach((b) => b.addEventListener("click", async () => {
  if (!confirm("Anulezi procesarea acestui video? Minutele rezervate se întorc în cont.")) return;
  ocupat(b, true);
  const r = await cere("/api/lucrari/" + b.dataset.anuleaza + "/anuleaza", {});
  if (r.ok) { window.location.reload(); return; }
  ocupat(b, false);
  alert(r.date.eroare);
}));

$$("[data-copiaza]").forEach((b) => b.addEventListener("click", async () => {
  const text = $("#" + b.dataset.copiaza).textContent;
  try {
    await navigator.clipboard.writeText(text);
    b.textContent = "Copiat";
  } catch (e) {
    b.textContent = "Selectează textul și copiază-l";
  }
}));

// ---------- plata (paywall pe lucrare și pe pagina de prețuri) ----------
$$("[data-plata]").forEach((form) => {
  if (!form.closest("[hidden]")) eveniment("paywall_vazut", location.pathname.split("/")[1]);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const plan = ($('input[name="plan"]:checked', form) || {}).value;
    const acord = $('input[name="acord"]', form).checked;
    if (!plan) { mesaj(form, "Alege un plan."); return; }
    if (!acord) { mesaj(form, "Bifează acordul pentru începerea imediată ca să poți plăti."); $('input[name="acord"]', form).focus(); return; }
    const btn = $("button[type=submit]", form);
    ocupat(btn, true);
    mesaj(form, "Te ducem la plata securizată...", "ok");
    const r = await cere("/api/plata", { plan, acord });
    if (r.ok) { window.location.assign(r.date.url); return; }
    ocupat(btn, false);
    if (r.status === 401 && r.date.urm) { window.location.assign(r.date.urm); return; }
    mesaj(form, r.date.eroare);
  });
});

const confirmare = $("#confirmare-plata");
if (confirmare) {
  const deschide = (plan) => {
    const radio = $('input[name="plan"][value="' + plan + '"]', confirmare);
    if (radio) radio.checked = true;
    confirmare.hidden = false;
    eveniment("plan_ales", plan);
    eveniment("paywall_vazut", "preturi");
    confirmare.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
    $('input[name="acord"]', confirmare).focus({ preventScroll: true });
  };
  $$("[data-alege-plan]").forEach((b) => b.addEventListener("click", () => deschide(b.dataset.alegePlan)));
  const din = new URLSearchParams(location.search).get("plan");
  if (din) deschide(din);
}
