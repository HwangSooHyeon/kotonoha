import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 개발 중: /api 는 엔진(uv run kotonoha --dev, 8765)으로 넘긴다. 배포본은 엔진이 화면과 /api 를 같은 출처에서 내준다.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true, proxy: { "/api": "http://127.0.0.1:8765" } },
  build: { outDir: "dist", emptyOutDir: true },
});
