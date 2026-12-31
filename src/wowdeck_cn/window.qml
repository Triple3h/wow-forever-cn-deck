import QtQuick
import QtQuick.Window
import QtWebEngine

Window {
    id: window
    title: "魔兽世界：无限 · 国服掌机助手"
    width: Math.min(1220, Screen.desktopAvailableWidth)
    height: Math.min(760, Screen.desktopAvailableHeight - 40)
    color: "#0c0b0a"
    visible: true

    WebEngineView {
        anchors.fill: parent
        focus: true
        backgroundColor: window.color
        profile: WebEngineProfile { offTheRecord: true }
        settings.javascriptCanOpenWindows: false
        readonly property string startUrl: "__WOWDECK_URL__"
        url: startUrl
        onNavigationRequested: function(request) {
            if (request.url.toString() !== startUrl)
                request.reject()
        }
        onLoadingChanged: function(info) {
            if (info.status === WebEngineView.LoadFailedStatus)
                Qt.exit(1)
        }
        onRenderProcessTerminated: function(status, code) {
            if (status !== WebEngineView.NormalTerminationStatus)
                Qt.exit(1)
        }
    }
}
