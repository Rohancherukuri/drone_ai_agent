import "@fontsource-variable/public-sans/wght.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { reportErrors } from "./lib/report";
import "./styles/base.css";
import "./styles/stage.css";
import "./styles/inspector.css";
import "./styles/pages.css";

reportErrors();
createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
