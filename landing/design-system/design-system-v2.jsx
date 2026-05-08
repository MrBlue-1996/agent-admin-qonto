/* global React, ReactDOM, useTweaks, TweaksPanel, TweakSection, TweakRadio */
const { useState, useEffect, useMemo } = React;

function Pebble({ size = 64, sm = false, color }) {
  return (
    <div className={'pebble' + (sm ? ' sm' : '')} style={{ width: size, height: size, background: color }}>
      <span className="eye l" /><span className="eye r" />
      <span className="smile" />
      <span className="blush l" /><span className="blush r" />
    </div>);

}

function Scribble() {
  return (
    <span className="scribble-under">
      <span style={{ position: 'relative', fontWeight: "700" }}>devis prêt</span>
      <svg viewBox="0 0 200 14" preserveAspectRatio="none" aria-hidden="true">
        <path d="M2 9 C 30 2, 60 14, 95 6 S 160 12, 198 5" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
    </span>);

}

function Waveform({ count = 48, color, anim = true }) {
  return (
    <div className="waveform" style={{ color }}>
      {Array.from({ length: count }).map((_, i) =>
      <span
        key={i}
        style={{
          background: color || 'var(--ink)',
          animationDelay: anim ? `${i % 9 * 0.07}s` : undefined,
          animationDuration: anim ? `${0.8 + i % 5 * 0.1}s` : undefined,
          animationPlayState: anim ? 'running' : 'paused'
        }} />

      )}
    </div>);

}

function StaticWave({ count = 26, color }) {
  const heights = useMemo(
    () => Array.from({ length: count }, (_, i) => 4 + Math.abs(Math.sin(i * 0.6) * 18) + Math.abs(Math.cos(i * 0.32) * 4)),
    [count]
  );
  return (
    <div className="wf">
      {heights.map((h, i) => <span key={i} style={{ height: h, background: color || 'var(--paper)' }} />)}
    </div>);

}

function Section({ num, title, note, children }) {
  return (
    <section className="section">
      <div className="section-head">
        <div className="section-num">№ {num}</div>
        <h2 className="section-title">{title}</h2>
        <div className="section-note">{note}</div>
      </div>
      {children}
    </section>);

}

function Colors() {
  const items = [
  { v: 'var(--ink)', name: 'Encre', token: '--ink', dark: true },
  { v: 'var(--bg)', name: 'Papier', token: '--bg' },
  { v: 'var(--bg-2)', name: 'Crème', token: '--bg-2' },
  { v: 'var(--warm)', name: 'Framboise', token: '--warm', dark: true },
  { v: 'var(--warm-2)', name: 'Jaune', token: '--warm-2' },
  { v: 'var(--cool)', name: 'Bleu', token: '--cool', dark: true },
  { v: 'var(--cool-2)', name: 'Violet', token: '--cool-2', dark: true },
  { v: 'var(--good)', name: 'Vert', token: '--good', dark: true },
  { v: 'var(--bad)', name: 'Rouge', token: '--bad', dark: true }];

  return (
    <div className="swatch-grid">
      {items.map((i) =>
      <div key={i.token} className={'swatch' + (i.dark ? ' dark' : '')} style={{ background: i.v }}>
          <div className="top">{i.name}</div>
          <div className="bot">{i.token}</div>
        </div>
      )}
    </div>);

}

function TypeShowcase() {
  const rows = [
  { name: 'display', specs: 'Serif · 72 / 0.96', cls: 't-display', sample: 'Dis-moi.' },
  { name: 'h1', specs: 'Serif · 48 / 1.05', cls: 't-h1', sample: 'Le devis Dupont est prêt.' },
  { name: 'h2', specs: 'Serif · 32 / 1.1', cls: 't-h2', sample: 'Trois minutes, et c’est dans ta boîte.' },
  { name: 'h3', specs: 'Sans 600 · 22', cls: 't-h3', sample: 'Détails du devis' },
  { name: 'body', specs: 'Sans 400 · 16', cls: 't-body', sample: 'Tu peux dicter une note vocale, ou écrire — Gary attendra patiemment.' },
  { name: 'small', specs: 'Sans 400 · 13.5', cls: 't-small', sample: 'TVA appliquée selon ton statut, modifiable d’une voix.' },
  { name: 'mono', specs: 'Mono · 12.5', cls: 't-mono', sample: 'INV-2026-0142   ·   2 478,00 €   ·   payé' },
  { name: 'hand', specs: 'Caveat · accent', cls: 't-hand', sample: 'note manuscrite — usage rare' }];

  return (
    <div className="card" style={{ padding: '8px 24px' }}>
      {rows.map((r) =>
      <div className="type-row" key={r.name}>
          <div className="name">{r.name}</div>
          <div className={'sample ' + r.cls}>{r.sample}</div>
          <div className="specs">{r.specs}</div>
        </div>
      )}
    </div>);

}

function Buttons() {
  return (
    <div className="grid g-2">
      <div className="card">
        <div className="card-label">Boutons</div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14, alignItems: 'center' }}>
          <button className="btn primary">Envoyer le devis</button>
          <button className="btn primary">Confirmer<span className="dot" /></button>
          <button className="btn ink">Voir l’aperçu</button>
          <button className="btn yellow">Brouillon</button>
          <button className="btn ghost sm">Annuler</button>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14, marginTop: 18, alignItems: 'center' }}>
          <button className="btn primary lg">Créer un devis</button>
          <button className="btn sm">Historique →</button>
          <span className="status"><span className="pulse" />en écoute</span>
        </div>
      </div>
      <div className="card">
        <div className="card-label">Champs</div>
        <div style={{ display: 'grid', gap: 14 }}>
          <div className="field">
            <label htmlFor="i-c">Client</label>
            <input id="i-c" className="input" defaultValue="Maison Dupont — restauration" />
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
            <div className="field">
              <label>Montant HT</label>
              <div className="input-wrap">
                <span className="input-prefix">€</span>
                <input className="input with-prefix" defaultValue="2 100,00" />
              </div>
            </div>
            <div className="field">
              <label>TVA</label>
              <div className="seg" role="tablist">
                <button aria-selected="false">0%</button>
                <button aria-selected="false">10%</button>
                <button aria-selected="true">20%</button>
              </div>
            </div>
          </div>
          <label className="check"><input type="checkbox" defaultChecked /> Envoyer une copie à mon adresse</label>
        </div>
      </div>
    </div>);

}

function VoiceStage() {
  const [listening, setListening] = useState(true);
  return (
    <div className="mic-stage">
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 22 }}>
        <button
          className="mic-button"
          onClick={() => setListening((v) => !v)}
          aria-label={listening ? 'Arrêter' : 'Parler'}>
          
          {listening && <><span className="ring" /><span className="ring r2" /><span className="ring r3" /></>}
          <span className="mic-glyph"><i /></span>
        </button>
        <span className="status"><span className="pulse" />{listening ? 'écoute · 00:08' : 'en pause'}</span>
      </div>
      <div>
        <div className="copy">
          <span style={{ fontStyle: 'italic' }}>« Fais-moi un devis pour Maison Dupont, deux mille cent euros HT, TVA vingt… »</span>
          <Waveform count={52} />
          <small>Gary recoupe avec ses mémoires : nom complet, SIRET, conditions habituelles. Tu valides avant que ça parte.</small>
        </div>
      </div>
    </div>);

}

function ChatPreview() {
  return (
    <div className="chat">
      <div className="bubble them" style={{ display: 'flex', alignItems: 'flex-start', gap: 12 }}>
        <Pebble size={36} sm color="var(--warm-2)" />
        <div>
          <div>Bonjour Léa. Tu veux qu’on prépare quelque chose ?</div>
          <div className="vmeta">Gary · 09:14</div>
        </div>
      </div>

      <div className="bubble me voice">
        <span className="play" />
        <StaticWave count={28} />
        <span className="dur">0:14</span>
      </div>

      <div className="bubble them" style={{ maxWidth: '82%' }}>
        <div style={{ marginBottom: 10, fontFamily: 'var(--serif)', fontSize: 19, lineHeight: 1.25 }}>
          Bien reçu. <strong style={{ fontWeight: 700 }}>Voilà ce que j’ai compris</strong> — confirme-moi avant que je l’envoie&nbsp;:
        </div>
        <div className="quote-card">
          <div className="qhead">
            <div className="qtitle">Devis · Maison Dupont</div>
            <div className="qid">D-2026-0142</div>
          </div>
          <div className="qrow muted"><span>Prestation</span><span>Quantité</span></div>
          <div className="qrow"><span>Refonte identité visuelle</span><span>1 forfait</span></div>
          <div className="qrow"><span>Acompte 30% à la signature</span><span>—</span></div>
          <div className="qtotal">
            <span style={{ fontFamily: 'var(--mono)', fontSize: 11, color: 'var(--ink-2)', letterSpacing: '0.06em', textTransform: 'uppercase' }}>Total TTC</span>
            <b>2 520,00 €</b>
          </div>
          <div className="qactions">
            <button className="btn primary sm">Envoyer à Léa</button>
            <button className="btn ghost sm">Modifier</button>
          </div>
        </div>
        <div className="vmeta" style={{ marginTop: 10 }}>Gary · à l’instant</div>
      </div>
    </div>);

}

function ListPreview() {
  const rows = [
  { who: 'Maison Dupont', sub: 'Devis · refonte identité', amt: '2 520,00 €', when: '09:14', tag: { label: 'en attente', cls: 'yellow' } },
  { who: 'Atelier Fleur', sub: 'Facture · prestation mars', amt: '1 080,00 €', when: 'hier', tag: { label: 'payé', cls: 'good' } },
  { who: 'Studio Karat', sub: 'Devis · site vitrine', amt: '4 200,00 €', when: '03 mai', tag: { label: 'envoyé', cls: 'cool' } },
  { who: 'Camille Roux', sub: 'Acompte · coaching', amt: '450,00 €', when: '28 avr', tag: { label: 'payé', cls: 'good' } }];

  const tones = ['var(--cool)', 'var(--warm)', 'var(--cool-2)', 'var(--good)'];
  return (
    <div className="list">
      {rows.map((r, i) =>
      <div className="row" key={i}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
            <div className="avatar" style={{ background: tones[i % tones.length] }}>{r.who[0]}</div>
            <div className="who"><b>{r.who}</b><small>{r.sub}</small></div>
          </div>
          <span className={'sticker ' + r.tag.cls}>{r.tag.label}</span>
          <span className="amt">{r.amt}</span>
          <span className="when">{r.when}</span>
        </div>
      )}
    </div>);

}

function Spacing() {
  const steps = [4, 8, 12, 16, 24, 32, 48, 64];
  return (
    <div className="grid g-2">
      <div className="card">
        <div className="card-label">Espacement (4 → 64)</div>
        <div className="space-scale">
          {steps.map((s) =>
          <div key={s} className="col">
              <div className="sp" style={{ height: s }} />
              <div style={{ fontFamily: 'var(--mono)', fontSize: 10, color: 'var(--ink-2)' }}>{s}</div>
            </div>
          )}
        </div>
      </div>
      <div className="card">
        <div className="card-label">Rayon</div>
        <div className="radius-grid">
          <div className="radius-card" style={{ borderRadius: 'var(--r-1)' }}>r-1</div>
          <div className="radius-card" style={{ borderRadius: 'var(--r-2)' }}>r-2</div>
          <div className="radius-card" style={{ borderRadius: 'var(--r-3)' }}>r-3</div>
          <div className="radius-card" style={{ borderRadius: '999px' }}>full</div>
        </div>
      </div>
    </div>);

}

const GARY_TWEAK_DEFAULTS = window.GARY_TWEAK_DEFAULTS || { palette: 'encre', shadows: 'on' };

function Tweaks() {
  const [tweaks, setTweak] = useTweaks(GARY_TWEAK_DEFAULTS);
  useEffect(() => {
    document.documentElement.dataset.palette = tweaks.palette;
    document.documentElement.style.setProperty('--shadow-1', tweaks.shadows === 'off' ? 'none' : '4px 4px 0 var(--ink)');
    document.documentElement.style.setProperty('--shadow-2', tweaks.shadows === 'off' ? 'none' : '6px 6px 0 var(--ink)');
  }, [tweaks]);
  return (
    <TweaksPanel title="Tweaks">
      <TweakSection title="Palette">
        <TweakRadio
          label="Direction"
          value={tweaks.palette}
          onChange={(v) => setTweak('palette', v)}
          options={[
          { value: 'encre', label: 'Encre' },
          { value: 'agrume', label: 'Agrume' },
          { value: 'menthe', label: 'Menthe' },
          { value: 'nuit', label: 'Nuit' }]
          } />
        
      </TweakSection>
      <TweakSection title="Style">
        <TweakRadio
          label="Ombres"
          value={tweaks.shadows}
          onChange={(v) => setTweak('shadows', v)}
          options={[
          { value: 'on', label: 'Avec' },
          { value: 'off', label: 'Sans' }]
          } />
        
      </TweakSection>
    </TweaksPanel>);

}

function App() {
  return (
    <div className="shell" data-screen-label="Design system v2">
      <header className="topbar">
        <div className="brand" style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
          <Pebble size={56} color="var(--warm-2)" />
          <div>
            <div className="brand-name">Gary</div>
            <div className="brand-tag">L’assistant des freelances qui n’ont pas le temps</div>
          </div>
        </div>
        <div className="crumbs">Design system · v0.2 · sketch</div>
      </header>

      <section className="hero" data-screen-label="Hero">
        <div>
          <div className="hero-eyebrow">Promesse produit</div>
          <h1 className="hero-title" style={{ fontWeight: "700" }}>
            Une note vocale,<br />
            un <Scribble /><br />
            en <em><span style={{ color: 'rgb(43, 108, 255)' }}>2 minutes</span></em>.
          </h1>
          <p className="hero-sub">
            Gary écoute, comprend, recoupe avec ce qu’il sait de ton activité, puis te
            montre un devis ou une facture à valider — jamais sans confirmer.
            Ce système réunit les briques visuelles qui rendent ça possible
            sans que ça ressemble à un outil de plus.
          </p>
        </div>
        <div className="hero-side">
          <div className="hero-bubble">
            « Devis 2 100€ HT pour Maison Dupont, TVA 20, refonte identité, acompte 30… »
            <small>Léa · note vocale · 0:14</small>
          </div>
          <div className="hero-bubble warm">
            Bien reçu. Je te prépare ça tout de suite — j’ai déjà leur SIRET en mémoire.
            <small>Gary · à l’instant</small>
          </div>
          <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 6 }}>
            <span className="sticker warm">2 minutes chrono</span>
            <span className="sticker">vocal · texte</span>
          </div>
        </div>
      </section>

      <Section num="01" title="Voix — l’élément central" note="Le bouton micro est le geste primaire. Tout le reste découle de la voix.">
        <div style={{ display: 'grid', gap: 24 }}>
          <VoiceStage />
          <div className="grid g-2">
            <div className="card">
              <div className="card-label">Transcription en direct</div>
              <div className="caption" style={{ fontFamily: "Geist" }}>
                « Fais-moi un devis pour Maison Dupont, deux mille cent euros HT, TVA vingt
                <span className="draft" style={{ fontFamily: "Geist" }}> pourcent, prestation refonte d’identité, acompte trente</span>
                <span className="cursor" />
              </div>
              <div className="status" style={{ marginTop: 16 }}><span className="pulse" />retranscription · 0:08</div>
            </div>
            <div className="card">
              <div className="card-label">Bouton micro — variantes</div>
              <div style={{ display: 'flex', gap: 32, alignItems: 'center', justifyContent: 'space-around', padding: '16px 0' }}>
                {[
                { label: 'repos', cls: '' },
                { label: 'écoute', cls: 'warm', anim: true },
                { label: 'envoi', cls: 'cool' }].
                map((b, i) =>
                <div key={i} style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 14 }}>
                    <button className={'mic-button ' + b.cls} style={{ '--size': '88px' }} aria-label={b.label}>
                      {b.anim && <><span className="ring" /><span className="ring r2" /></>}
                      <span className="mic-glyph" style={{ width: 24, height: 36 }}><i /></span>
                    </button>
                    <span className="t-mono" style={{ color: 'var(--ink-2)' }}>{b.label}</span>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      </Section>

      <Section num="02" title="Conversation" note="Bulles franches avec contour. Une bulle = une intention. Le devis arrive comme un objet posé sur la table.">
        <div className="grid" style={{ gridTemplateColumns: '1.05fr 0.95fr' }}>
          <ChatPreview />
          <div style={{ display: 'flex', flexDirection: 'column', gap: 22 }}>
            <div className="card">
              <div className="card-label">Liste devis & factures</div>
              <ListPreview />
            </div>
            <div className="card">
              <div className="card-label">Stickers de statut</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center' }}>
                <span className="sticker warm">en attente</span>
                <span className="sticker good">payé</span>
                <span className="sticker cool">envoyé</span>
                <span className="sticker yellow">brouillon</span>
                <span className="sticker">archivé</span>
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 18, alignItems: 'center', marginTop: 16 }}>
                <span className="status"><span className="pulse" />en écoute</span>
                <span className="status"><span className="pulse" style={{ background: 'var(--warm)' }} /> envoi à Léa…</span>
                <span className="status" style={{ color: 'var(--ink-2)' }}>· brouillon · sauvé 09:14</span>
              </div>
            </div>
          </div>
        </div>
      </Section>

      <Section num="03" title="Couleurs" note="Encre profonde + papier presque blanc. Accents francs et plats — pensés pour être vus.">
        <Colors />
        <div style={{ marginTop: 22, display: 'flex', alignItems: 'center', gap: 14, fontFamily: 'var(--mono)', fontSize: 12, color: 'var(--ink-2)' }}>
          <span className="sticker flat cool">primaire</span>
          bleu réservé aux confirmations qui engagent ·
          <span className="sticker flat warm">accent</span>
          framboise pour les statuts et touches éditoriales.
        </div>
      </Section>

      <Section num="04" title="Typographie" note="Serif éditorial pour ce qui compte. Sans neutre pour l’interface. Caveat manuscrit en accent rare.">
        <TypeShowcase />
      </Section>

      <Section num="05" title="Boutons & champs" note="Trait noir épais. Une ombre solide qui se lève au clic — l’interface a du poids et répond.">
        <Buttons />
      </Section>

      <Section num="06" title="Espacement & rayon" note="Échelle 4-8-12-16-24-32-48-64. Rayons généreux mais pas mous.">
        <Spacing />
      </Section>

      <footer className="footer">
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <Pebble size={32} sm color="var(--warm)" />
          <span>Gary · design system</span>
        </div>
        <span>v0.2 — sketch · mai 2026</span>
      </footer>

      <Tweaks />
    </div>);

}

ReactDOM.createRoot(document.getElementById('root')).render(<App />);