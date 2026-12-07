// Open the tutorial once, right after the extension is installed.
chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === "install") chrome.tabs.create({ url: chrome.runtime.getURL("tutorial.html") });
});
