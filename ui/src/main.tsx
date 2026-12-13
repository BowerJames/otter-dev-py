import "@xyflow/react/dist/style.css";
import "./page.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";

import { App } from "./App";

// The server is on this machine: an answer comes at once or not at all, whether or not there is internet.
const client = new QueryClient({ defaultOptions: { queries: { retry: false, networkMode: "always" } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
