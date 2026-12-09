import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

// Self-hosted Google-style geometric variable fonts (FRONTEND_DESIGN.md §3.2).
import "@fontsource-variable/plus-jakarta-sans";
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/roboto-mono";

import { App } from "./App";
import "./index.css";
import { warmUpApi } from "./services/warmUpApi";

// Once per page load, before React renders, so a cold Cloud Run instance starts right away.
void warmUpApi();

const container = document.getElementById("root");
if (container === null) {
  throw new Error("Root element #root not found");
}

createRoot(container).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
