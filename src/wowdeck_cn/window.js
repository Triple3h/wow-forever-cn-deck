// macOS 本地预览。使用系统 AppKit 和 WebKit，窗口关闭时结束宿主进程。
ObjC.import("AppKit");
ObjC.import("WebKit");

ObjC.registerSubclass({
    name: "WowDeckDelegate",
    methods: {
        "applicationShouldTerminateAfterLastWindowClosed:": {
            types: ["bool", ["id"]],
            implementation: function () { return true; }
        }
    }
});

function run() {
    const app = $.NSApplication.sharedApplication;
    const delegate = $.WowDeckDelegate.alloc.init;
    app.delegate = delegate;
    app.setActivationPolicy($.NSApplicationActivationPolicyRegular);

    const screen = $.NSScreen.mainScreen.visibleFrame;
    const rect = $.NSMakeRect(0, 0, Math.min(1220, screen.size.width),
                               Math.min(760, screen.size.height - 40));
    const style = $.NSWindowStyleMaskTitled | $.NSWindowStyleMaskClosable |
                  $.NSWindowStyleMaskMiniaturizable | $.NSWindowStyleMaskResizable;
    const window = $.NSWindow.alloc.initWithContentRectStyleMaskBackingDefer(
        rect, style, $.NSBackingStoreBuffered, false);
    window.title = "魔兽世界：无限 · 国服掌机助手";
    window.releasedWhenClosed = false;
    const config = $.WKWebViewConfiguration.alloc.init;
    config.websiteDataStore = $.WKWebsiteDataStore.nonPersistentDataStore;
    const view = $.WKWebView.alloc.initWithFrameConfiguration(rect, config);
    window.contentView = view;
    window.center;
    window.makeKeyAndOrderFront(null);
    app.activateIgnoringOtherApps(true);
    const url = "__WOWDECK_URL__";
    view.loadRequest($.NSURLRequest.requestWithURL($.NSURL.URLWithString(url)));
    app.run;
}
