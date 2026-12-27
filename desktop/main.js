const { app, BrowserWindow } = require("electron");
const { spawn } = require("child_process");
const path = require("path");

const HEADLESS = process.argv.includes("--headless");
const PORT = process.env.TOREN_PORT || "8790";
const HOST = "127.0.0.1";

let serverProc = null;

function startServer() {
  const python = process.platform === "win32" ? "python" : "python3";
  const script = path.join(__dirname, "..", "toren_server.py");
  serverProc = spawn(python, [script, "--host", HOST, "--port", PORT], {
    stdio: "inherit",
  });
  serverProc.on("exit", (code) => {
    if (code !== 0 && code !== null) console.error("server exited", code);
  });
}

function createWindow() {
  const win = new BrowserWindow({
    width: 900,
    height: 700,
    webPreferences: { contextIsolation: true },
  });
  win.loadURL(`http://${HOST}:${PORT}`);
}

app.whenReady().then(() => {
  startServer();
  if (!HEADLESS) {
    setTimeout(createWindow, 1500);
  }
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => {
  if (serverProc) serverProc.kill();
});
