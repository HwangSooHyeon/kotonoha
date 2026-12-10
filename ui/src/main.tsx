import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

// 엔진은 같은 PC에 있으므로 자주 새로 고쳐도 된다. 진행 상황은 SSE 알림으로 바로 고친다.
const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 2_000, refetchOnWindowFocus: true, retry: 1 } },
});

document.addEventListener("copy", (e) => {
  // phrase.ts·pathBreaks가 넣은 줄바꿈 기회(보이지 않는 글자)는 화면에만 둔다: 복사한 경로·주소·원문에 섞이면 붙여 넣어도 맞지 않는다
  const text = window.getSelection()?.toString() ?? "";
  if (!text.includes("\u200b") || !e.clipboardData) return;
  e.clipboardData.setData("text/plain", text.split("\u200b").join(""));
  e.preventDefault();
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
