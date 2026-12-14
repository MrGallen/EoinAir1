import { expect, test } from "@playwright/test";

test("renders the flight search shell", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "EoinAir" })).toBeVisible();
  await expect(page.getByText("Search setup")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Search flights" }),
  ).toBeVisible();
});
