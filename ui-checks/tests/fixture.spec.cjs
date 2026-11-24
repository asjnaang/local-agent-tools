const { test, expect } = require('@playwright/test');

test.beforeEach(async ({ page }) => {
  await page.goto('/');
});

test('source project hides installed-app controls', async ({ page }) => {
  await expect(page.getByLabel('Source mode')).toHaveValue('project');
  await expect(page.getByLabel('Project folder')).toBeVisible();
  await expect(page.getByLabel('Installed application')).toBeHidden();
  await expect(page.getByText('Bundle ID', { exact: true })).toBeHidden();
});

test('installed mode offers local fixture choices and selected bundle', async ({ page }) => {
  await page.getByLabel('Source mode').selectOption('installed');
  await expect(page.getByLabel('Project folder')).toBeHidden();
  const applications = page.getByLabel('Installed application');
  await expect(applications).toBeVisible();
  await expect(applications.locator('option')).toHaveCount(2);
  await applications.selectOption('org.example.reader');
  await expect(page.getByTestId('bundle-value')).toHaveText('org.example.reader');
});

test('source project visual baseline', async ({ page }) => {
  await expect(page.getByRole('main')).toHaveScreenshot('project.png');
});

test('installed application visual baseline', async ({ page }) => {
  await page.getByLabel('Source mode').selectOption('installed');
  await expect(page.getByRole('main')).toHaveScreenshot('installed.png');
});
