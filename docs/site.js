"use strict";

const button = document.querySelector("#copy");
const commands = document.querySelector("#commands");
const status = document.querySelector("#copy-status");
if (navigator.clipboard?.writeText) {
  button.hidden = false;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(commands.textContent);
      status.textContent = "Commands copied.";
    } catch {
      status.textContent = "Clipboard unavailable. Select and copy the commands directly.";
    }
  });
}
