import { expect, type Page, test } from "@playwright/test";

/** The style guide in each mode docs/ui-style-guide.md §8 asks for, as full-page screenshots. */
const MODES = [
  { name: "light", scheme: "light" as const, reducedTransparency: false },
  { name: "dark", scheme: "dark" as const, reducedTransparency: false },
  { name: "reduced-transparency", scheme: "light" as const, reducedTransparency: true },
];

async function open(page: Page, scheme: "light" | "dark", reducedTransparency: boolean) {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
  await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
  if (reducedTransparency) {
    // Playwright has no option for it yet: set the media feature through the DevTools protocol.
    const session = await page.context().newCDPSession(page);
    await session.send("Emulation.setEmulatedMedia", {
      features: [
        { name: "prefers-reduced-transparency", value: "reduce" },
        { name: "prefers-color-scheme", value: scheme },
      ],
    });
  }
  await page.goto("/styleguide");
  await expect(page.getByText("Pane on the newsroom desk")).toBeVisible();
  return errors;
}

for (const mode of MODES) {
  test(`styleguide renders in ${mode.name} mode`, async ({ page }) => {
    const errors = await open(page, mode.scheme, mode.reducedTransparency);
    const dark = await page.evaluate(() => document.documentElement.classList.contains("dark"));
    expect(dark).toBe(mode.scheme === "dark");
    if (mode.reducedTransparency) {
      const reduced = await page.evaluate(
        () => window.matchMedia("(prefers-reduced-transparency: reduce)").matches,
      );
      expect(reduced).toBe(true);
    }
    await page.waitForTimeout(500); // glass filters settle after first paint
    await page.screenshot({ path: `screenshots/styleguide-${mode.name}.png`, fullPage: true });
    expect(errors).toEqual([]);
  });
}
