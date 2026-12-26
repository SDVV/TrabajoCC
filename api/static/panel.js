'use strict';

const FUENTES = {
  olist: { nombre: 'Olist', color: '#257de0' },
  thelook: { nombre: 'TheLook', color: '#f47230' },
  online_retail_uci: { nombre: 'Online Retail UCI', color: '#00b894' },
};
const AZUL = '#257de0', NARANJA = '#f47230', TINTA = '#14213a', TINTA_2 = '#55627a', REJILLA = '#e3e9f2';
// Rampa de un solo tono para magnitudes (mapa y meses fuertes)
const RAMPA = [[204, 227, 253], [106, 171, 241], [37, 125, 224], [14, 61, 126]];
const QUIETO = matchMedia('(prefers-reduced-motion: reduce)').matches;
const MINUTOS = 15, REFRESCO_MS = 10000;
const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'set', 'oct', 'nov', 'dic'];

const $ = id => document.getElementById(id);
const numero = (n, dec = 0) => n == null ? '–'
  : n.toLocaleString('es-PE', { minimumFractionDigits: dec, maximumFractionDigits: dec });
const compacto = n => n == null ? '–'
  : n >= 1e6 ? numero(n / 1e6, 2) + ' M' : n >= 1e4 ? numero(n / 1e3, 1) + ' K' : numero(n);
const eje = n => n >= 1e6 ? n / 1e6 + ' M' : n >= 1e4 ? n / 1e3 + ' K' : numero(n);
const porcentaje = n => n == null ? '–' : numero(n * 100, 1) + '%';
const mesCorto = m => MESES[+m.slice(5) - 1] + ' ' + m.slice(0, 4);
const hora = iso => new Date(iso).toLocaleTimeString('es-PE', { hour: '2-digit', minute: '2-digit', hour12: false });
const nombreFuente = f => FUENTES[f]?.nombre ?? f;
// Las categorías del streaming llegan como "tops_&_tees"
const nombreCategoria = c => (c ?? '').replaceAll('_', ' ').replace(/(^|\s)\S/g, l => l.toUpperCase());

function url(ruta, params = {}) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();
  return q ? `${ruta}?${q}` : ruta;
}

function tono(t) {
  const x = Math.min(Math.max(t, 0), 1) * (RAMPA.length - 1), i = Math.min(Math.floor(x), RAMPA.length - 2);
  return `rgb(${RAMPA[i].map((c, k) => Math.round(c + (RAMPA[i + 1][k] - c) * (x - i))).join(',')})`;
}

function crear(etiqueta, clase, contenido) {
  const e = document.createElement(etiqueta);
  if (clase) e.className = clase;
  if (contenido != null) e.append(contenido);
  return e;
}

// El número avanza del valor anterior al nuevo, para que se note qué cambió
const valores = {};
function animar(id, valor, formato) {
  const desde = valores[id] ?? 0;
  valores[id] = valor;
  if (valor == null || QUIETO || desde === valor) { $(id).textContent = formato(valor); return; }
  const inicio = performance.now();
  const paso = ahora => {
    if (valores[id] !== valor) return;   // llegó un valor más nuevo
    const t = Math.min((ahora - inicio) / 500, 1);
    $(id).textContent = formato(t < 1 ? desde + (valor - desde) * (1 - (1 - t) ** 3) : valor);
    if (t < 1) requestAnimationFrame(paso);
  };
  requestAnimationFrame(paso);
}

// Minigráfico de fondo de cada indicador
function chispa(id, datos) {
  const svg = $(id), max = Math.max(...datos), NS = 'http://www.w3.org/2000/svg';
  if (datos.length < 2 || !max) { svg.replaceChildren(); return; }
  const puntos = datos.map((v, i) => `${(100 * i / (datos.length - 1)).toFixed(2)},${(38 - 34 * v / max).toFixed(2)}`);
  svg.setAttribute('viewBox', '0 0 100 40');
  svg.setAttribute('preserveAspectRatio', 'none');
  const area = document.createElementNS(NS, 'path'), linea = document.createElementNS(NS, 'polyline');
  area.setAttribute('d', `M0,40 L${puntos.join(' L')} L100,40 Z`);
  linea.setAttribute('points', puntos.join(' '));
  svg.replaceChildren(area, linea);
}

async function pedir(ruta, params, signal) {
  const r = await fetch(url(ruta, params), { signal });
  if (!r.ok) {
    const cuerpo = await r.json().catch(() => ({}));
    throw new Error(typeof cuerpo.detail === 'string' ? cuerpo.detail : `La API respondió ${r.status}`);
  }
  return r.json();
}

/* Los datos entran como texto o nodos, nunca se interpretan como HTML.
   columnas: [título, función que da el texto o nodo, ¿numérica?] */
function tabla(id, columnas, filas) {
  const t = document.createElement('table');
  const cabeza = t.createTHead().insertRow();
  for (const [titulo, , num] of columnas) {
    const th = document.createElement('th');
    th.scope = 'col';
    th.textContent = titulo;
    if (num) th.className = 'n';
    cabeza.append(th);
  }
  const cuerpo = t.createTBody();
  for (const f of filas) {
    const tr = cuerpo.insertRow();
    for (const [, valor, num] of columnas) {
      const td = tr.insertCell();
      td.append(valor(f));
      if (num) td.className = 'n';
    }
  }
  if (!filas.length) {
    const td = cuerpo.insertRow().insertCell();
    td.colSpan = columnas.length;
    td.textContent = 'Sin datos para mostrar';
  }
  $(id).replaceChildren(t);
}

/* ------------------------------------------------------------ gráficos */

const graficos = {};

// Escribe el valor al final de cada barra horizontal
const valorEnBarra = {
  id: 'valorEnBarra',
  afterDatasetsDraw(grafico, _, opciones) {
    if (!opciones.activo) return;
    const { ctx, data } = grafico;
    ctx.save();
    ctx.fillStyle = TINTA;
    ctx.font = '600 14px system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    grafico.getDatasetMeta(0).data.forEach((b, i) => ctx.fillText(compacto(data.datasets[0].data[i]), b.x + 6, b.y));
    ctx.restore();
  },
};

function dibujar(id, config, vacio) {
  $(id).parentElement.classList.toggle('vacio', vacio);
  if (!window.Chart) return;
  if (graficos[id]) {
    graficos[id].data = config.data;
    graficos[id].options = config.options;
    graficos[id].update();
  } else {
    graficos[id] = new Chart($(id), config);
  }
}

function opciones(extra) {
  return { responsive: true, maintainAspectRatio: false, animation: QUIETO ? false : { duration: 500 }, ...extra };
}

function barras(id, etiquetas, valores, colores = AZUL, alClic) {
  const movil = innerWidth < 620, corto = movil ? 17 : 30;
  dibujar(id, {
    type: 'bar',
    data: { labels: etiquetas, datasets: [{ data: valores, backgroundColor: colores, maxBarThickness: 24, borderRadius: 5 }] },
    plugins: [valorEnBarra],
    options: opciones({
      indexAxis: 'y',
      ...(alClic && clicable(alClic)),
      layout: { padding: { right: 70 } },
      plugins: {
        legend: { display: false }, valorEnBarra: { activo: true },
        tooltip: { callbacks: { label: c => ' USD ' + numero(c.raw, 2) } },
      },
      scales: {
        x: { display: false, beginAtZero: true },
        y: {
          grid: { display: false }, border: { color: '#c2c2c2' },
          ticks: {
            color: TINTA, autoSkip: false, font: { size: movil ? 12 : 14 },
            callback(v) { const t = this.getLabelForValue(v); return t.length > corto ? t.slice(0, corto - 1) + '…' : t; },
          },
        },
      },
    }),
  }, !valores.length);
}

// Un clic en el gráfico filtra; el cursor lo anticipa
function clicable(alClic) {
  return {
    onClick: (_, marcas) => { if (marcas.length) alClic(marcas[0].index); },
    onHover: (ev, marcas) => { ev.native.target.style.cursor = marcas.length ? 'pointer' : ''; },
  };
}

function degradado(color, alfa = 0.35) {
  const [r, g, b] = color.match(/\w\w/g).map(h => parseInt(h, 16));
  return ({ chart: { ctx, chartArea: a } }) => {
    if (!a) return `rgba(${r},${g},${b},${alfa / 2})`;
    const d = ctx.createLinearGradient(0, a.top, 0, a.bottom);
    d.addColorStop(0, `rgba(${r},${g},${b},${alfa})`);
    d.addColorStop(1, `rgba(${r},${g},${b},0.02)`);
    return d;
  };
}

function ejes(formatoX) {
  return {
    x: { grid: { display: false }, border: { color: '#c2c2c2' }, ticks: { maxRotation: 0, autoSkipPadding: 18, ...formatoX } },
    y: { beginAtZero: true, border: { display: false }, grid: { color: REJILLA }, ticks: { callback: eje, maxTicksLimit: 6 } },
  };
}

/* ----------------------------------------------------- histórico (OLAP) */

// Todos los meses del rango, para que los periodos sin ventas se vean como huecos
function rangoMeses(desde, hasta) {
  const meses = [];
  let [a, m] = desde.split('-').map(Number);
  for (let clave = desde; clave <= hasta;) {
    meses.push(clave);
    if (++m > 12) { m = 1; a++; }
    clave = `${a}-${String(m).padStart(2, '0')}`;
  }
  return meses;
}

// Más de 3 meses seguidos sin ventas se resumen en un corte (null)
function conCortes(meses, hayVentas) {
  const salida = [];
  for (let i = 0; i < meses.length;) {
    let j = i;
    while (j < meses.length && !hayVentas.has(meses[j])) j++;
    if (j - i > 3) salida.push(null); else salida.push(...meses.slice(i, j));
    if (j < meses.length) salida.push(meses[j]);
    i = j + 1;
  }
  return salida;
}

function pintarMeses(datos) {
  const meses = datos.length
    ? conCortes(rangoMeses(datos[0].anio_mes, datos.at(-1).anio_mes), new Set(datos.map(d => d.anio_mes))) : [];
  $('nota-mes').textContent = 'USD por fuente. El último mes puede estar incompleto.'
    + (meses.includes(null) ? ' Se omiten los periodos largos sin ventas.' : '');
  const fuentes = Object.keys(FUENTES).filter(f => datos.some(d => d.fuente === f));
  dibujar('g-mes', {
    type: 'line',
    data: {
      labels: meses.map(m => m ? mesCorto(m) : '⋯'),
      datasets: fuentes.map(f => {
        const porMes = new Map(datos.filter(d => d.fuente === f).map(d => [d.anio_mes, d.ventas_usd]));
        return {
          label: nombreFuente(f), data: meses.map(m => porMes.get(m) ?? null),
          borderColor: FUENTES[f].color, backgroundColor: degradado(FUENTES[f].color), fill: true,
          pointBackgroundColor: FUENTES[f].color, borderWidth: 3, tension: 0.25, pointRadius: porMes.size < 3 ? 4 : 0, pointHoverRadius: 5,
        };
      }),
    },
    options: opciones({
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { align: 'start', labels: { usePointStyle: true, pointStyle: 'line', pointStyleWidth: 28 } },
        tooltip: { filter: c => c.raw != null, callbacks: { label: c => ` ${c.dataset.label}: USD ${numero(c.raw, 2)}` } },
      },
      scales: ejes(),
    }),
  }, !datos.length);
  tabla('t-mes', [['Mes', d => mesCorto(d.anio_mes)], ['Fuente', d => nombreFuente(d.fuente)],
    ['Pedidos', d => numero(d.pedidos), true], ['Ventas USD', d => numero(d.ventas_usd, 2), true]], datos);
}

function alternarFiltro(campo, valor) {
  const s = $('filtros').elements[campo];
  s.value = s.value === valor ? '' : valor;
  cargarHistorico();
}

function pintarFuentes(datos, elegida) {
  const total = datos.reduce((s, d) => s + d.ventas_usd, 0);
  const color = d => (FUENTES[d.fuente]?.color ?? TINTA_2) + (elegida && d.fuente !== elegida ? '40' : '');
  dibujar('g-fuente', {
    type: 'doughnut',
    data: { labels: datos.map(d => nombreFuente(d.fuente)),
      datasets: [{ data: datos.map(d => d.ventas_usd), backgroundColor: datos.map(color), borderColor: '#fff', borderWidth: 3 }] },
    plugins: [{
      id: 'centro',
      afterDraw({ ctx, chartArea: a, config }) {
        const { valor, texto } = config.options.plugins.centro;
        ctx.save();
        ctx.textAlign = 'center';
        ctx.fillStyle = TINTA;
        ctx.font = '700 24px system-ui, sans-serif';
        ctx.fillText(valor, (a.left + a.right) / 2, (a.top + a.bottom) / 2 + 2);
        ctx.fillStyle = TINTA_2;
        ctx.font = '14px system-ui, sans-serif';
        ctx.fillText(texto, (a.left + a.right) / 2, (a.top + a.bottom) / 2 + 22);
        ctx.restore();
      },
    }],
    options: opciones({
      cutout: '68%',
      ...clicable(i => alternarFiltro('fuente', datos[i].fuente)),
      plugins: { legend: { display: false }, centro: { valor: compacto(total), texto: 'USD en total' },
        tooltip: { callbacks: { label: c => ` USD ${numero(c.raw, 2)} (${porcentaje(c.raw / total)})` } } },
    }),
  }, !datos.length);
  const maximo = Math.max(...datos.map(d => d.ventas_usd));
  $('l-fuente').replaceChildren(...datos.map(d => {
    const boton = crear('button'), barra = crear('i');
    boton.type = 'button';
    boton.setAttribute('aria-pressed', d.fuente === elegida);
    boton.append(crear('span', '', nombreFuente(d.fuente)), crear('b', '', `${compacto(d.ventas_usd)} · ${porcentaje(d.ventas_usd / total)}`), barra);
    barra.style.cssText = `width:${100 * d.ventas_usd / maximo}%;background:${color(d)}`;
    boton.onclick = () => alternarFiltro('fuente', d.fuente);
    return boton;
  }));
  tabla('t-fuente', [['Fuente', d => nombreFuente(d.fuente)], ['Desde', d => mesCorto(d.desde)],
    ['Hasta', d => mesCorto(d.hasta)], ['Pedidos', d => numero(d.pedidos), true],
    ['Ventas USD', d => numero(d.ventas_usd, 2), true]], datos);
}

// Contornos de países (Natural Earth), una sola descarga
const ATLAS = 'https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/countries-110m.json';
const NOMBRE_EN_MAPA = { 'United States': 'United States of America', 'Czech Republic': 'Czechia' };
let atlas;
async function pintarMapa(datos, elegido) {
  if (!window.ChartGeo) {
    $('g-mapa').parentElement.classList.add('vacio');
    return;
  }
  atlas ??= fetch(ATLAS).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(a => ChartGeo.topojson.feature(a, a.objects.countries).features.filter(f => f.properties.name !== 'Antarctica'));
  let paises;
  try {
    paises = await atlas;
  } catch (e) {
    atlas = undefined;                    // se reintenta con el próximo filtro
    console.warn('Mapa no disponible:', e.message);
    $('g-mapa').parentElement.classList.add('vacio');
    return;
  }
  if (datos !== ultimoRanking) return;    // ya hay datos de otro filtro
  const enMapa = new Map(datos.map(d => [NOMBRE_EN_MAPA[d.pais] ?? d.pais, d]));
  const montos = datos.map(d => d.ventas_usd).filter(v => v > 0);
  const min = Math.log(Math.min(...montos)), max = Math.log(Math.max(...montos));
  const filas = paises.map(f => ({ feature: f, value: enMapa.get(f.properties.name)?.ventas_usd ?? 0, d: enMapa.get(f.properties.name) }));
  const nombres = new Set(paises.map(f => f.properties.name));
  const fuera = datos.filter(d => !nombres.has(NOMBRE_EN_MAPA[d.pais] ?? d.pais)).map(d => d.pais);
  $('nota-mapa').textContent = 'Ventas en USD por país, en escala logarítmica.'
    + (fuera.length ? ` Sin contorno en el mapa: ${fuera.join(', ')}.` : '');
  $('escala').hidden = !montos.length;
  $('escala-min').textContent = montos.length ? 'USD ' + compacto(Math.min(...montos)) : '';
  $('escala-max').textContent = montos.length ? 'USD ' + compacto(Math.max(...montos)) : '';
  dibujar('g-mapa', {
    type: 'choropleth',
    data: { labels: paises.map(f => f.properties.name), datasets: [{
      data: filas, outline: paises,
      backgroundColor: filas.map(f => f.value > 0 ? tono(max > min ? 0.12 + 0.88 * (Math.log(f.value) - min) / (max - min) : 1) : '#e6ebf3'),
      borderColor: filas.map(f => f.d && f.d.pais === elegido ? NARANJA : '#ffffff'),
      borderWidth: filas.map(f => f.d && f.d.pais === elegido ? 3 : 0.6),
      hoverBackgroundColor: filas.map(f => f.value > 0 ? '#f47230' : '#e6ebf3'),
    }] },
    options: opciones({
      animation: false,
      onClick: (_, m) => { const f = m.length && filas[m[0].index]; if (f?.d) alternarFiltro('pais', f.d.pais); },
      onHover: (ev, m) => { ev.native.target.style.cursor = m.length && filas[m[0].index].d ? 'pointer' : ''; },
      scales: { projection: { axis: 'x', projection: 'naturalEarth1' }, color: { axis: 'x', display: false } },
      plugins: { legend: { display: false }, tooltip: {
        filter: c => !!filas[c.dataIndex].d,
        callbacks: { label: c => ` ${filas[c.dataIndex].d.pais}: USD ${numero(filas[c.dataIndex].value, 2)}` } } },
    }),
  }, !datos.length);
}

function pintarCalor(serie) {
  const porMes = new Map();
  serie.forEach(d => porMes.set(d.anio_mes, (porMes.get(d.anio_mes) ?? 0) + d.ventas_usd));
  const anios = [...new Set(serie.map(d => d.anio_mes.slice(0, 4)))].sort().reverse();
  const t = crear('table'), cabeza = t.createTHead().insertRow(), cuerpo = t.createTBody();
  cabeza.append(crear('th'), ...MESES.map(m => crear('th', '', m)));
  for (const a of anios) {
    const fila = cuerpo.insertRow();
    fila.append(crear('th', '', a));
    const ventas = MESES.map((_, i) => porMes.get(`${a}-${String(i + 1).padStart(2, '0')}`));
    const mejor = Math.max(...ventas.map(v => v ?? 0));
    ventas.forEach((v, i) => {
      const celda = fila.insertCell();
      const texto = `${MESES[i]} ${a}: ${v == null ? 'sin ventas' : 'USD ' + numero(v, 2)}`;
      celda.title = texto;
      celda.setAttribute('aria-label', texto);
      if (v != null) celda.style.background = tono(v / mejor);
    });
  }
  $('calor').replaceChildren(anios.length ? t : 'Sin datos para mostrar');
}

function pintarRanking(tipo, datos, titulo, clave, nombre, colores, alClic) {
  barras('g-' + tipo, datos.map(d => nombre(d[clave])), datos.map(d => d.ventas_usd), colores, alClic);
  tabla('t-' + tipo, [[titulo, d => nombre(d[clave])], ['Unidades', d => numero(d.unidades), true],
    ['Ventas USD', d => numero(d.ventas_usd, 2), true]], datos);
}

function pintarCategorias(datos) {
  // UCI no trae categoría: su "Sin Categoria" taparía al resto, así que va en la nota
  const sin = datos.find(d => /^sin.categoria$/i.test(d.categoria));
  const conCategoria = datos.filter(d => d !== sin);
  const separar = sin && conCategoria.length;
  $('nota-categorias').textContent = separar
    ? `USD acumulados. Aparte: USD ${compacto(sin.ventas_usd)} sin categoría (Online Retail UCI no la registra)`
    : 'USD acumulados';
  pintarRanking('categorias', (separar ? conCategoria : datos).slice(0, 10), 'Categoría', 'categoria', nombreCategoria);
}

let cargaHistorico, ultimoRanking;
async function cargarHistorico() {
  cargaHistorico?.abort();               // descarta respuestas de filtros anteriores
  cargaHistorico = new AbortController();
  const { signal } = cargaHistorico;
  const f = Object.fromEntries(new FormData($('filtros')));
  for (const s of $('filtros').querySelectorAll('select')) s.classList.toggle('con-filtro', !!s.value);
  try {
    // Fuentes y países no se filtran a sí mismos: se resalta lo elegido y se conserva el contexto
    const [k, serie, fuentes, categorias, paises] = await Promise.all([
      pedir('/ventas/kpis', f, signal),
      pedir('/ventas/serie-mensual', f, signal),
      pedir('/ventas/resumen-fuentes', { ...f, fuente: '' }, signal),
      pedir('/ventas/top-categorias', { ...f, top: 11 }, signal),
      pedir('/ventas/top-paises', { ...f, pais: '', top: 50 }, signal),
    ]);
    $('error-historico').hidden = true;
    animar('k-ventas', k.ventas_usd, compacto);
    $('k-ventas-nota').textContent = k.desde
      ? `USD ${numero(k.ventas_usd)} · ${mesCorto(k.desde)} a ${mesCorto(k.hasta)} · ${k.paises} ${k.paises === 1 ? 'país' : 'países'}`
      : 'Sin ventas con estos filtros';
    animar('k-pedidos', k.pedidos, n => numero(n));
    animar('k-ticket', k.ticket_promedio_usd, n => numero(n, 2));
    const porMes = Object.values(serie.datos.reduce((g, d) => {
      const m = g[d.anio_mes] ??= { v: 0, p: 0 };
      m.v += d.ventas_usd;
      m.p += d.pedidos;
      return g;
    }, {}));
    chispa('s-ventas', porMes.map(m => m.v));
    chispa('s-pedidos', porMes.map(m => m.p));
    chispa('s-ticket', porMes.map(m => m.p ? m.v / m.p : 0));
    pintarMeses(serie.datos);
    pintarCalor(serie.datos);
    pintarFuentes(fuentes.datos, f.fuente);
    pintarCategorias(categorias.datos);
    const top = paises.datos.slice(0, 10);
    pintarRanking('paises', top, 'País', 'pais', p => p,
      top.map(d => f.pais && d.pais !== f.pais ? AZUL + '40' : AZUL), i => alternarFiltro('pais', top[i].pais));
    ultimoRanking = paises.datos;
    pintarMapa(paises.datos, f.pais);
  } catch (e) {
    if (e.name === 'AbortError') return;
    $('error-historico').textContent = `No se pudieron cargar las ventas. ${e.message}`;
    $('error-historico').hidden = false;
  }
}

let filtrosListos;
async function cargarFiltros() {
  try {
    const d = await pedir('/ventas/filtros');
    const { anio, fuente, pais } = $('filtros').elements;
    d.anios.forEach(a => anio.add(new Option(a, a)));
    d.fuentes.forEach(f => fuente.add(new Option(nombreFuente(f), f)));
    d.paises.forEach(p => pais.add(new Option(p, p)));
    const inventario = $('filtros-demanda').elements;
    d.paises.forEach(p => inventario.pais.add(new Option(p, p)));
    d.categorias.forEach(c => inventario.categoria.add(new Option(c, c)));
    if (d.categorias.includes('Jeans')) inventario.categoria.value = 'Jeans';
    d.anios.forEach(a => $('filtros-reporte').elements.anio.add(new Option(a, a)));
  } catch (e) {
    console.warn('Filtros no disponibles:', e.message);
  }
}

/* --------------------------------------------------------- tiempo real */

function pintarEstado(e) {
  $('estado').dataset.estado = e.activo ? 'activo' : 'inactivo';
  $('estado-texto').textContent = e.activo ? '✓ Streaming activo' : '⚠ Sin datos recientes';
  let detalle = 'Todavía no hay ventanas en BigQuery. Enciende Dataflow y el simulador de clics.';
  if (e.ultima_ventana) {
    const s = Math.max(0, e.segundos_desde_ultima);
    const hace = s < 120 ? `${s} s` : s < 7200 ? `${Math.round(s / 60)} min`
      : s < 172800 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} días`;
    detalle = `La última ventana de 1 minuto cerró hace ${hace}.`
      + (e.activo ? '' : ' Revisa que Dataflow y el simulador estén encendidos.');
  }
  $('estado-detalle').textContent = detalle;
}

// Los minutos sin eventos no generan ventana en Dataflow: se completan con cero
function completarMinutos(datos) {
  if (!datos.length) return [];
  const porHora = new Map(datos.map(d => [Date.parse(d.ventana_inicio), d]));
  const filas = [];
  for (let t = Date.parse(datos[0].ventana_inicio); t <= Date.parse(datos.at(-1).ventana_inicio); t += 60000) {
    filas.push(porHora.get(t) ?? { ventana_inicio: new Date(t).toISOString(), eventos: 0, compras: 0, ingresos_usd: 0 });
  }
  return filas;
}

function pintarMinutos(datos) {
  const filas = completarMinutos(datos);
  const labels = filas.map(d => hora(d.ventana_inicio));
  const base = { animation: false, interaction: { mode: 'index', intersect: false }, scales: ejes() };
  dibujar('g-eventos', {
    type: 'bar',
    data: { labels, datasets: [{ data: filas.map(d => d.eventos), backgroundColor: filas.map((_, i) => i === filas.length - 1 ? NARANJA : AZUL),
      maxBarThickness: 32, borderRadius: 5 }] },
    options: opciones({ ...base, plugins: { legend: { display: false },
      tooltip: { callbacks: { label: c => ` ${numero(c.raw)} eventos` } } } }),
  }, !filas.length);
  dibujar('g-ingresos', {
    type: 'line',
    data: { labels, datasets: [{ data: filas.map(d => d.ingresos_usd), borderColor: '#00a888', backgroundColor: degradado('#00b894', 0.45),
      fill: true, borderWidth: 3, tension: 0.25, pointBackgroundColor: '#00a888', pointRadius: filas.length < 3 ? 4 : 0, pointHoverRadius: 5 }] },
    options: opciones({ ...base, plugins: { legend: { display: false },
      tooltip: { callbacks: { label: c => ` USD ${numero(c.raw, 2)}` } } } }),
  }, !filas.length);
  tabla('t-minutos', [['Minuto', d => hora(d.ventana_inicio)], ['Eventos', d => numero(d.eventos), true],
    ['Compras', d => numero(d.compras), true], ['Ingresos USD', d => numero(d.ingresos_usd, 2), true]], [...filas].reverse());
  chispa('s-eventos', filas.map(d => d.eventos));
  chispa('s-compras', filas.map(d => d.compras));
  chispa('s-ingresos', filas.map(d => d.ingresos_usd));
}

// Embudo horizontal: el alto de cada tramo es proporcional a sus eventos
function pintarEmbudo(r) {
  const NS = 'http://www.w3.org/2000/svg';
  const pasos = ['vistas', 'carritos', 'compras'], n = pasos.map(p => r[p] ?? 0), max = Math.max(...n);
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 300 100');
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('aria-hidden', 'true');
  const alto = n.map(v => max ? 48 * v / max : 0);
  if (max) pasos.forEach((_, i) => {
    const a = alto[i], b = alto[i + 1] ?? alto[i], x = i * 100, d = document.createElementNS(NS, 'path');
    // Tramo recto con el valor del paso y una curva hacia el siguiente
    d.setAttribute('d', `M${x},${50 - a} H${x + 55} C${x + 80},${50 - a} ${x + 75},${50 - b} ${x + 99},${50 - b}`
      + ` V${50 + b} C${x + 75},${50 + b} ${x + 80},${50 + a} ${x + 55},${50 + a} H${x} Z`);
    d.setAttribute('fill', ['#1b64be', '#00a888', NARANJA][i]);
    svg.append(d);
  });
  $('embudo').replaceChildren(...pasos.map((p, i) => {
    const caja = crear('div');
    caja.append(crear('span', '', p[0].toUpperCase() + p.slice(1)), crear('b', '', numero(n[i])),
      crear('small', '', i && n[0] ? porcentaje(n[i] / n[0]) + ' de las vistas' : ' '));
    return caja;
  }), svg);
}

function conBarra(texto, parte) {
  const caja = crear('span', 'con-barra', texto), barra = crear('i');
  barra.style.width = `${100 * parte}%`;
  caja.append(barra);
  return caja;
}

let cargandoTiempoReal = false;
async function cargarTiempoReal() {
  if (cargandoTiempoReal || document.hidden || $('vista-tiempo-real').hidden) return;
  cargandoTiempoReal = true;             // no encima peticiones si BigQuery demora
  try {
    const p = { minutos: MINUTOS };
    const [estado, r, minutos, categorias] = await Promise.all([
      pedir('/tiempo-real/estado'), pedir('/tiempo-real/resumen', p),
      pedir('/tiempo-real/por-minuto', p), pedir('/tiempo-real/por-categoria', p),
    ]);
    pintarEstado(estado);
    animar('r-eventos', r.eventos ?? 0, n => numero(n));
    animar('r-compras', r.compras ?? 0, n => numero(n));
    animar('r-ingresos', r.ingresos_usd ?? 0, n => numero(n, 2));
    animar('r-conversion', r.tasa_conversion, porcentaje);
    pintarMinutos(minutos.datos);
    pintarEmbudo(r);
    const maximo = Math.max(0, ...categorias.datos.map(d => d.ingresos_usd));
    tabla('t-tiempo-real', [['Categoría', d => conBarra(nombreCategoria(d.categoria), maximo ? d.ingresos_usd / maximo : 0)], ['Eventos', d => numero(d.eventos), true],
      ['Vistas', d => numero(d.vistas), true], ['Carritos', d => numero(d.carritos), true],
      ['Compras', d => numero(d.compras), true], ['Ingresos USD', d => numero(d.ingresos_usd, 2), true],
      ['Conversión', d => porcentaje(d.tasa_conversion), true]], categorias.datos);
    $('actualizado').textContent = 'Actualizado a las ' + new Date().toLocaleTimeString('es-PE', { hour12: false });
  } catch (e) {
    $('estado').dataset.estado = 'error';
    $('estado-texto').textContent = '✕ No se pudo actualizar';
    $('estado-detalle').textContent = `${e.message} Se reintenta cada 10 segundos.`;
  } finally {
    $('avance').classList.remove('corre');
    void $('avance').offsetWidth;         // reinicia la animación de 10 s
    $('avance').classList.add('corre');
    cargandoTiempoReal = false;
  }
}

/* -------------------------------------------------- servicios para apps */

// Muestra la petición exacta, para probarla o copiarla en la app
function enlace(id, ruta, params) {
  $(id).href = url(ruta, params);
  $(id).textContent = 'GET ' + url(ruta, params);
}

function avisoApps(e) {
  $('error-apps').hidden = !e;
  if (e) $('error-apps').textContent = `No se pudo cargar el servicio. ${e.message}`;
}

let cargandoTendencias = false;
async function cargarTendencias() {
  if (cargandoTendencias || document.hidden || $('vista-apps').hidden) return;
  cargandoTendencias = true;
  const p = { minutos: MINUTOS };
  enlace('url-tendencias', '/app/tendencias', p);
  try {
    const { datos } = await pedir('/app/tendencias', p);
    $('l-tendencias').replaceChildren(...(datos.length ? datos.map(d => {
      const li = crear('li');
      li.append(crear('b', '', nombreCategoria(d.categoria)), crear('span', '', `${numero(d.compras)} compras · USD ${numero(d.ingresos_usd, 2)}`));
      return li;
    }) : [crear('li', '', 'Sin compras recientes')]));
  } catch (e) {
    avisoApps(e);
  } finally {
    cargandoTendencias = false;
  }
}

function crecimiento(d) {
  const c = d.crecimiento_ventas_pct;
  if (c == null) return crear('span', 'cambio', 'Sin año anterior');
  const texto = `${c > 0 ? '▲ +' : c < 0 ? '▼ ' : ''}${numero(c, 1)}%`;
  return d.comparable ? crear('span', 'cambio ' + (c > 0 ? 'sube' : c < 0 ? 'baja' : ''), texto)
    : crear('span', 'cambio', `${texto} (${d.meses} vs ${d.meses_anio_anterior} meses)`);
}

const pedidosEnCurso = {};
// Descarta la respuesta anterior si el usuario cambia el filtro antes de que llegue
function senal(nombre) {
  pedidosEnCurso[nombre]?.abort();
  pedidosEnCurso[nombre] = new AbortController();
  return pedidosEnCurso[nombre].signal;
}

async function cargarReporte() {
  const p = Object.fromEntries(new FormData($('filtros-reporte')));
  enlace('url-reporte', '/reportes/kpis', p);
  try {
    const { datos } = await pedir('/reportes/kpis', p, senal('reporte'));
    avisoApps();
    const maximo = Math.max(0, ...datos.map(d => d.ventas_usd));
    tabla('t-reporte', [['Año', d => d.anio], ['Fuente', d => nombreFuente(d.fuente)],
      ['Ventas USD', d => conBarra(numero(d.ventas_usd), maximo ? d.ventas_usd / maximo : 0)], ['Pedidos', d => numero(d.pedidos), true],
      ['Ticket USD', d => numero(d.ticket_promedio_usd, 2), true], ['Crecimiento', crecimiento, true]], datos);
  } catch (e) {
    if (e.name !== 'AbortError') avisoApps(e);
  }
}

function pintarDemanda(d) {
  const serie = d?.serie ?? [], py = d?.proyeccion;
  $('d-promedio').textContent = d ? numero(d.promedio_mensual.unidades, 1) + ' unidades' : '–';
  $('d-promedio-usd').textContent = d ? 'USD ' + numero(d.promedio_mensual.ventas_usd, 2) : '';
  $('d-mes').textContent = py?.anio_mes ? `Proyección para ${mesCorto(py.anio_mes)}` : 'Proyección';
  $('d-proyeccion').textContent = py ? numero(py.unidades, 1) + ' unidades' : '–';
  $('d-proyeccion-usd').textContent = py ? 'USD ' + numero(py.ventas_usd, 2) : '';

  const meses = serie.map(m => m.anio_mes);
  if (py?.anio_mes && !meses.includes(py.anio_mes)) meses.push(py.anio_mes);
  const ultimo = serie.filter(m => m.completo).at(-1);
  const real = new Map(serie.map(m => [m.anio_mes, m.unidades]));
  dibujar('g-demanda', {
    type: 'line',
    data: {
      labels: meses.map(mesCorto),
      datasets: [
        { label: 'Unidades vendidas', data: meses.map(m => real.get(m) ?? null), borderColor: '#00a888', backgroundColor: degradado('#00b894'),
          fill: true, tension: 0.25, pointBackgroundColor: '#00a888', borderWidth: 3, pointRadius: serie.length < 3 ? 4 : 0, pointHoverRadius: 5 },
        { label: 'Proyección', data: meses.map(m => m === py?.anio_mes ? py.unidades : m === ultimo?.anio_mes ? ultimo.unidades : null),
          borderColor: NARANJA, backgroundColor: NARANJA, borderDash: [6, 4], borderWidth: 2,
          pointRadius: meses.map(m => m === py?.anio_mes ? 7 : 0), pointHoverRadius: 6 },
      ],
    },
    options: opciones({
      interaction: { mode: 'index', intersect: false },
      layout: { padding: { right: 8 } },
      plugins: {
        legend: { align: 'start', labels: { usePointStyle: true, pointStyle: 'line', pointStyleWidth: 28 } },
        tooltip: { filter: c => c.raw != null && (c.datasetIndex === 0 || meses[c.dataIndex] === py?.anio_mes),
          callbacks: { label: c => ` ${c.dataset.label}: ${numero(c.raw, c.datasetIndex)}` } },
      },
      scales: ejes(),
    }),
  }, !serie.length);
  tabla('t-demanda', [['Mes', m => mesCorto(m.anio_mes) + (m.completo ? '' : ' (en curso)')],
    ['Unidades', m => numero(m.unidades), true], ['Ventas USD', m => numero(m.ventas_usd, 2), true]], [...serie].reverse());
}

async function cargarDemanda() {
  const p = Object.fromEntries(new FormData($('filtros-demanda')));
  if (!p.categoria) return;              // la lista de categorías todavía no llega
  enlace('url-demanda', '/inventario/demanda', p);
  try {
    const { datos } = await pedir('/inventario/demanda', p, senal('demanda'));
    avisoApps();
    pintarDemanda(datos[0]);
  } catch (e) {
    if (e.name !== 'AbortError') avisoApps(e);
  }
}

/* ------------------------------------------------------------ pestañas */

const VISTAS = ['historico', 'tiempo-real', 'apps'];
const PORTADA = {
  historico: ['Ventas globales, de 2010 a hoy', 'Tres fuentes integradas en una sola vista, con montos en USD.'],
  'tiempo-real': ['Lo que está pasando ahora', 'Cada clic del sitio llega al tablero cuando se cierra su minuto.'],
  apps: ['El back-end inteligente de las apps', 'Tres servicios listos para que el cliente los consuma.'],
};
const cargadas = new Set();

function mostrar(vista) {
  for (const v of VISTAS) {
    const activa = v === vista;
    $('vista-' + v).hidden = !activa;   // id distinto del hash: si no, el navegador salta a la sección
    $('tab-' + v).setAttribute('aria-selected', activa);
    $('tab-' + v).tabIndex = activa ? 0 : -1;
    // Los servicios para apps se alimentan de las dos rutas
    document.querySelector(`[data-ruta="${v}"]`)?.classList.toggle('activa', activa || vista === 'apps');
  }
  [$('titular').textContent, $('bajada').textContent] = PORTADA[vista];
  if (vista === 'tiempo-real') cargarTiempoReal();
  if (vista === 'apps') cargarTendencias();
  if (cargadas.has(vista)) return;
  cargadas.add(vista);
  if (vista === 'historico') cargarHistorico();
  if (vista === 'apps') { cargarReporte(); filtrosListos.then(cargarDemanda); }
}

// La pestaña queda en la URL: /panel#tiempo-real abre directo la vista en vivo
function segunUrl() {
  const v = location.hash.slice(1);
  mostrar(VISTAS.includes(v) ? v : 'historico');
}

function iniciar() {
  $('aviso-graficos').hidden = !!window.Chart;
  if (window.Chart) {
    Chart.defaults.font.family = 'system-ui, "Segoe UI", sans-serif';
    Chart.defaults.font.size = 14;
    Chart.defaults.color = TINTA_2;
  }
  for (const v of VISTAS) {
    $('tab-' + v).addEventListener('click', () => { history.replaceState(null, '', '#' + v); mostrar(v); });
    $('tab-' + v).addEventListener('keydown', ev => {
      if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
      const paso = ev.key === 'ArrowRight' ? 1 : -1;
      const otra = $('tab-' + VISTAS.at((VISTAS.indexOf(v) + paso) % VISTAS.length));
      otra.focus();
      otra.click();
    });
  }
  $('filtros').addEventListener('change', cargarHistorico);
  $('filtros').addEventListener('submit', ev => ev.preventDefault());
  $('filtros').addEventListener('reset', () => setTimeout(cargarHistorico));  // tras vaciar los campos
  $('filtros-reporte').addEventListener('change', cargarReporte);
  $('filtros-demanda').addEventListener('change', cargarDemanda);
  addEventListener('hashchange', segunUrl);
  const refrescar = () => { cargarTiempoReal(); cargarTendencias(); };   // cada una revisa si su pestaña está visible
  document.addEventListener('visibilitychange', refrescar);
  setInterval(refrescar, REFRESCO_MS);
  pedir('/').then(d => { $('modo-demo').hidden = !d.modo_demo; }).catch(() => {});
  filtrosListos = cargarFiltros();
  segunUrl();
}

iniciar();
