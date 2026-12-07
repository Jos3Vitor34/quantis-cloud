import "@testing-library/jest-dom/vitest";

// Every test starts in English with nothing remembered (jsdom's language is en-US).
afterEach(() => {
  localStorage.clear();
  document.documentElement.lang = "";
});
