"use strict";

const byId = id => document.getElementById(id);
const buttons = Array.from(document.querySelectorAll(".switch button"));
const picker = byId("tool");
let current;

function showTool() {
  const tool = current.tools[picker.selectedIndex];
  byId("description").textContent = tool.description;
  byId("mode").textContent = tool.readonly ? "Read only" : "Requires write access";
  byId("mode").classList.toggle("write", !tool.readonly);
  byId("steps").replaceChildren(...tool.steps.map(step => {
    const item = document.createElement("li");
    item.textContent = step;
    return item;
  }));
  byId("yaml").textContent = tool.yaml;
}

function showSample(index) {
  current = samples[index];
  buttons.forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
  const ratio = 100 * current.tokens / current.rawTokens;
  byId("ops").textContent = current.operations;
  byId("tools").textContent = current.tools.length;
  byId("saving").textContent = (100 - ratio).toFixed(1) + "%";
  byId("raw").textContent = current.rawTokens.toLocaleString("en-US");
  byId("tokens").textContent = current.tokens.toLocaleString("en-US");
  byId("ratio").style.width = ratio + "%";
  byId("manifest").href = "https://github.com/nurasss/Kurator/tree/main/examples/" + current.slug;
  picker.replaceChildren(...current.tools.map(tool => new Option(tool.name)));
  picker.selectedIndex = 0;
  showTool();
}

buttons.forEach((button, i) => button.addEventListener("click", () => showSample(i)));
picker.addEventListener("change", showTool);
showSample(0);

for (const pre of document.querySelectorAll("pre")) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Copy";
  button.className = "copy";
  button.addEventListener("click", async () => {
    const code = pre.querySelector("code");
    try {
      await navigator.clipboard.writeText(code.textContent);
      button.textContent = "Copied";
    } catch {
      const selection = window.getSelection();
      selection.selectAllChildren(code);
      button.textContent = "Selected";
    }
    setTimeout(() => { button.textContent = "Copy"; }, 1800);
  });
  pre.append(button);
}

const nav = document.querySelector("nav");
const links = Array.from(nav.querySelectorAll("a"));
const sections = links.map(link => document.querySelector(link.hash));
let active = -1;
function updateSection() {
  const atEnd = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
  const index = atEnd ? sections.length - 1
    : Math.max(0, sections.findLastIndex(section => section.getBoundingClientRect().top <= 145));
  if (index === active) return;
  links[active]?.removeAttribute("aria-current");
  active = index;
  links[index].setAttribute("aria-current", "location");
  if (nav.scrollWidth > nav.clientWidth) {
    nav.scrollLeft = links[index].offsetLeft - nav.clientWidth / 3;
  }
}
window.addEventListener("scroll", updateSection, { passive: true });
window.addEventListener("resize", updateSection);
updateSection();
