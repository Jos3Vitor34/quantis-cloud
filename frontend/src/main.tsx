import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

// Self-hosted variable fonts (FRONTEND_DESIGN.md §3.2). The serif's opsz build carries the
// optical-size axis as well as weight, so headlines and figures get the display cut.
import "@fontsource-variable/source-serif-4/opsz.css";
import "@fontsource-variable/source-sans-3";
import "@fontsource-variable/source-code-pro";

import { App } from "./App";
import "./index.css";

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
