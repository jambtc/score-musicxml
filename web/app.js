"use strict";
const $ = selector => document.querySelector(selector);
const run = $("#run"), stopButton = $("#stop"), file = $("#file"), pages = $("#pages");
let dict = {}, selected, limits, controller, token;
const t = (key, values = {}) => (dict[key] || key).replace(/\{(\w+)\}/g, (_, name) => values[name]);
const urls = [];
function url(blob) {
  const value = URL.createObjectURL(blob);
  urls.push(value);
  return value;
}
function statusText(message, error = false) {
  $("#status").textContent = message;
  $("#status").classList.toggle("error", error);
}
function clear() {
  urls.splice(0).forEach(value => URL.revokeObjectURL(value));
  $("#results").hidden = true;
  pages.onchange = null;
  pages.replaceChildren();
  document.querySelectorAll(".pair article").forEach(panel=>{panel.onscroll=null;});
  $("#score").replaceWith(Object.assign(document.createElement("div"),{id:"score"}));
  $("#report").textContent = "";
  statusText("");
}
async function verification(signal) {
  if (!limits.beta) return "";
  statusText(t("Checking browser"));
  const {nonce} = await (await api("challenge", {signal})).json();
  const encoder = new TextEncoder();
  for (let start = 0; start < 2000000; start += 128) {
    signal.throwIfAborted();
    const batch = Array.from({length:128}, (_,i) => nonce + ":" + (start+i));
    const hashes = await Promise.all(batch.map(value => crypto.subtle.digest("SHA-256", encoder.encode(value))));
    const index = hashes.findIndex(hash => new DataView(hash).getUint16(0) === 0);
    if (index >= 0) return batch[index];
  }
  throw new Error(t("Verification failed"));
}
async function api(path, options = {}, proof = "") {
  const response = await fetch("/api/" + path, {
    ...options,
    headers: {"X-Score":"1", "X-Job": token || "", ...(options.body ? {"Content-Type":"application/pdf","X-Proof":proof} : {})}
  });
  if (!response.ok) {
    // A proxy or a restarting server may answer without a JSON body.
    const detail = await response.json().then(body => body.detail, () => null);
    throw new Error(t(typeof detail === "string" ? detail : "Connection failed"));
  }
  return response;
}
function pick(item) {
  if (controller || !item) return;
  clear();
  selected = null;
  run.disabled = true;
  $("#hint").hidden = false;
  $("#name").textContent = item.name;
  if (!/\.pdf$/i.test(item.name) || (item.type && item.type !== "application/pdf"))
    return statusText(t("Select a PDF"), true);
  if (!item.size) return statusText(t("Invalid or empty PDF"), true);
  if (item.size > limits.bytes) return statusText(t("File too large"), true);
  selected = item;
  $("#hint").hidden = true;
  run.disabled = false;
  run.textContent = t("Convert");
}
function report(info) {
  const rows = [];
  if (info.failed_page) rows.push(t("Stopped on page {failed_page}", info));
  if (info.pages) {
    rows.push(t("Pages included {processed}/{pages}", info), info.types.map((v,i) => (i+1)+" · "+t(v)).join(" / "));
    if (!info.error && info.processed < info.pages) rows.push(t("Some pages were skipped"));
  }
  if (info.notes) {
    rows.push(t("{measures} measures · {notes} notes", info));
    if (info.octaveRestarts) rows.push(t("Repeated octave markings merged · {octaveRestarts}", info));
    if (info.clefsFixed) rows.push(t("Octave treble clefs restored at system start · {clefsFixed}", info));
    if (info.fifteenLines) rows.push(t("15ma lines read from the page, notes moved two octaves · {fifteenLines}", info));
    if (info.pedalsAdded) rows.push(t("Damper pedal from PDF · {pedalsAdded} measures (release at barline)", info));
    if (info.pedalMarks) rows.push(t("Damper pedal from page image · {pedalMarks} marks", info));
    if (info.voltasRemoved) rows.push(t("Volta brackets not printed on the page removed · {voltasRemoved}", info));
    if (info.metersRemoved) rows.push(t("Meter changes not matching the measures removed · {metersRemoved}", info));
    for (const [part,bar,message] of info.warnings) rows.push(part+" · "+bar+" · "+t(message));
    rows.push(t("Review chords, voices and page transitions manually."));
  }
  $("#report").textContent = rows.join("\n");
  statusText(t(info.error || info.state)+" · "+info.seconds+" s", !!info.error);
}
// OSMD lays out the complete score so clefs, key and meter survive page turns.
// Use ordinal positions for the drawing range, regardless of printed bar numbers.
function layoutPages(doc, included) {
  const ranges = new Map();
  let index = 0, range;
  const measures = doc.querySelectorAll("part:first-of-type > measure");
  measures.forEach((measure, i) => {
    const layout = measure.querySelector(":scope > print");
    if (!i || layout?.getAttribute("new-page") === "yes") {
      range = {first:i+1, starts:[i+1]};
      ranges.set(included[index++], range);
    } else if (layout?.getAttribute("new-system") === "yes") {
      range.starts.push(i+1);
    }
    range.last = i+1;
  });
  return index === included.length ? ranges : null;
}

// Keep each SVG system intact. Move it only if the PDF and SVG staff counts
// agree and the resulting rows have enough room for every musical symbol.
function alignRows(svg, systems, centers, ratio) {
  const height = svg.viewBox.baseVal.width * ratio;
  const rows = [];
  let i = 0;
  for (const system of systems) {
    const lines = system.StaffLines;
    const count = lines.length;
    if (!count || i+count > centers.length) return false;
    const middle = (lines[0].PositionAndShape.AbsolutePosition.y +
      lines.at(-1).PositionAndShape.AbsolutePosition.y + 4) * 5;
    const target = height * (centers[i] + centers[i+count-1]) / 2;
    rows.push({middle, offset:target-middle, count, nodes:[], top:Infinity, bottom:-Infinity});
    i += count;
  }
  if (i !== centers.length || !rows.length) return false;
  const groups = Array.from(svg.children);
  if (groups.filter(g=>g.classList.contains("osmd-staffline")).length !== i) return false;
  let index = 0, remaining = rows[0].count;
  for (const g of groups) {
    const box = g.getBBox();
    let row = rows[index];
    if (g.classList.contains("osmd-staffline")) {
      if (!remaining) {
        row = rows[++index];
        remaining = row.count;
      }
      remaining--;
    } else {
      const distance = r => Math.abs(r.middle - box.y - box.height/2);
      row = rows.reduce((a,b)=>distance(a)<distance(b) ? a : b);
    }
    row.nodes.push(g);
    row.top = Math.min(row.top, box.y + row.offset);
    row.bottom = Math.max(row.bottom, box.y + box.height + row.offset);
  }
  if (rows.some((row,j)=>row.top < (j ? rows[j-1].bottom+4 : 0) || row.bottom > height)) return false;
  for (const row of rows) {
    for (const g of row.nodes) {
      g.setAttribute("transform", "translate(0 "+row.offset+") "+(g.getAttribute("transform") || ""));
    }
  }
  svg.viewBox.baseVal.height = height;
  svg.setAttribute("height", String(height));
  return true;
}

function drawPage(display, range, centers, image) {
  const node = $("#score");
  display.setOptions({drawFromMeasureNumber:range.first,drawUpToMeasureNumber:range.last});
  let matched = false;
  for (const width of [1150,1450,1800,2300,3000,4200]) {
    node.style.width = width+"px";
    display.render();
    const systems = display.GraphicSheet.MusicPages.flatMap(page=>page.MusicSystems);
    const svg = node.querySelector("svg");
    if (!svg || !systems.length) throw new Error();
    matched = systems.length === range.starts.length && systems.every((s,i)=>
      s.GraphicalMeasures.length === (range.starts[i+1] ?? range.last+1)-range.starts[i]);
    if (!matched) continue;
    if (!centers.length || !image.naturalWidth ||
        systems.reduce((sum,s)=>sum+s.StaffLines.length,0)!==centers.length) break;
    if (alignRows(svg,systems,centers,image.naturalHeight/image.naturalWidth)) break;
  }
  node.style.width = "";
  return matched;
}

function syncScroll(source, target) {
  const max = source.scrollHeight - source.clientHeight;
  const next = max ? source.scrollTop / max * (target.scrollHeight-target.clientHeight) : 0;
  if (Math.abs(target.scrollTop-next)>1) target.scrollTop = next;
}

async function preview(xml, images, info, signal) {
  const image = $("img[alt=PDF]");
  const node = $("#score");
  const left = image.closest("article"), right = node.closest("article");
  const doc = new DOMParser().parseFromString(await xml.text(),"application/xml");
  const ranges = layoutPages(doc, info.included);
  const display = new opensheetmusicdisplay.OpenSheetMusicDisplay(node,{
    autoResize:false, drawTitle:false, drawPartNames:false, backend:"svg",
    newSystemFromXML:true, drawMeasureNumbersOnlyAtSystemStart:true,
    stretchLastSystemLine:true, autoGenerateMultipleRestMeasuresFromRestMeasures:false
  });
  await display.load(doc);
  pages.replaceChildren(...images.map((blob,i)=>new Option((i+1)+" / "+images.length,url(blob))));
  pages.onchange = async () => {
    const page = pages.selectedIndex+1;
    const range = ranges?.get(page);
    image.src = pages.value;
    left.scrollTop = right.scrollTop = 0;
    node.style.visibility = "hidden";
    $("#range").textContent = "";
    $("#notice").textContent = "";
    try {
      await image.decode();
      if (page !== pages.selectedIndex+1 || signal.aborted || !node.isConnected) return;
      if (!range) {
        $("#notice").textContent = t(ranges ? "No score detected on this page" : "Page mapping unavailable");
        return;
      }
      $("#range").textContent = t("Measures {first}–{last}",range);
      if (!drawPage(display,range,info.staffCenters[page-1],image))
        $("#notice").textContent = t("Line breaks may differ from the PDF");
      node.style.visibility = "";
      left.scrollTop = right.scrollTop = 0;
    } catch {
      if (page === pages.selectedIndex+1 && !signal.aborted)
        $("#notice").textContent = t("OSMD could not render the score");
    }
  };
  left.onscroll = () => syncScroll(left,right);
  right.onscroll = () => syncScroll(right,left);
  await pages.onchange();
}

async function show(info, signal) {
  const get = async name => (await api("files/"+name,{signal})).blob();
  const [xml, mxl, ...images] = await Promise.all(["score.musicxml","score.mxl",
    ...info.types.map((_,i)=>i+".jpg")].map(get));
  signal.throwIfAborted();
  const links = document.querySelectorAll("nav a");
  const stem = selected.name.replace(/\.pdf$/i, "") || "score";
  links[0].download = stem + ".musicxml";
  links[1].download = stem + ".mxl";
  links[0].href = url(xml);
  links[1].href = url(mxl);
  $("#results").hidden = false;
  try {
    await preview(xml, images, info, signal);
  } catch {
    statusText(t("OSMD could not render the score"), true);
  }
}
async function release() {
  if (!token) return;
  try { await api("job",{method:"DELETE"}); } catch { /* Server TTL still applies. */ }
  token = null;
}
run.onclick = async () => {
  clear();
  file.disabled = run.disabled = true;
  stopButton.hidden = $("progress").hidden = false;
  controller = new AbortController();
  const {signal} = controller;
  try {
    await release();
    signal.throwIfAborted();
    const proof = await verification(signal);
    signal.throwIfAborted();
    statusText(t("Uploading"));
    // Retain the job handle even when cancellation is requested during upload.
    token = (await (await api("jobs",{method:"POST",body:selected},proof)).json()).token;
    const start = Date.now();
    while (true) {
      signal.throwIfAborted();
      const info = await (await api("job",{signal})).json();
      if (["done","error"].includes(info.state)) {
        report(info);
        if (!info.error) await show(info,signal);
        signal.throwIfAborted();
        break;
      }
      const label = info.current ? t("Processing page {current} of {pages}", info) : t(info.state);
      statusText(label+" · "+Math.floor((Date.now()-start)/1000)+" s");
      await new Promise(resolve=>setTimeout(resolve,700));
    }
  } catch (error) {
    clear();
    statusText(signal.aborted ? t("Cancelled") : error instanceof TypeError ? t("Connection failed") : error.message, !signal.aborted);
  } finally {
    await release();
    controller = null;
    run.textContent = t("Retry");
    file.disabled = run.disabled = false;
    stopButton.hidden = $("progress").hidden = true;
  }
};
stopButton.onclick = () => controller?.abort();
async function init() {
  // The server already sends Italian text when the browser prefers it: lang tells the script.
  if (document.documentElement.lang === "it" || navigator.language.startsWith("it")) {
    dict = await (await fetch("/web/it.json")).json();
    document.documentElement.lang = "it";
    document.querySelectorAll("[data-t]:not(meta)").forEach(node=>{node.textContent=t(node.textContent);});
  }
  limits = await (await api("limits")).json();
  $("#mode").textContent = t(limits.beta ? "Beta · server conversion" : "Local conversion");
  $("#privacy").hidden = !limits.beta;
  $("#limits").textContent = t("Up to {size} MiB · {pages} pages · server TTL {seconds} s",
    {size:limits.bytes/1048576,pages:limits.pages,seconds:limits.ttl});
  file.onchange = () => pick(file.files[0]);
  const drop = $("#drop");
  drop.ondragover = event => {event.preventDefault();drop.classList.add("active");};
  drop.ondragleave = () => drop.classList.remove("active");
  drop.ondrop = event => {event.preventDefault();drop.ondragleave();pick(event.dataTransfer.files[0]);};
}
init().catch(()=>statusText(t("Connection failed"),true));
