# AliExpress Coins login export (Chrome extension)

Sends your AliExpress login from Chrome on a computer to the
[AliExpress Coins add-on](../aliexpress_coins/DOCS.md#importing-the-login-from-a-computer),
so you don't have to log in again in the add-on's phone-sized browser.

## Install

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Tap **Load unpacked** and pick this `extension` folder.
3. A tutorial opens in a new tab and walks you through the rest: turn on the add-on's
   port, copy the setup code from the panel and paste it in the extension. The **?**
   button in the extension opens it again.

## Use

Log in to AliExpress in Chrome, open the extension and tap **Send login to Home Assistant**.
Without the add-on's port, tap **Copy login to paste in the panel** and paste the text there.

## What it can see

- It reads only cookies for `aliexpress.com`, `aliexpress.us` and `aliexpress.ru`.
- It reaches only the add-on address you save, after Chrome asks you to allow it.
- It stores only the address and token from the setup code, in the extension's local storage.
