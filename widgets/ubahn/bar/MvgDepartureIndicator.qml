import qs.modules.common
import qs.modules.common.widgets
import qs.services
import QtQuick
import QtQuick.Layouts

MouseArea {
    id: root
    readonly property var next: MvgDepartures.next
    readonly property int minutes: next ? MvgDepartures.minutesUntil(next) : -1

    implicitWidth: rowLayout.implicitWidth + 12
    implicitHeight: Appearance.sizes.barHeight
    hoverEnabled: !Config.options.bar.tooltips.clickToShow
    onClicked: MvgDepartures.getData()

    RowLayout {
        id: rowLayout
        anchors.centerIn: parent
        spacing: 4

        Rectangle { // U6 line badge
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: lineText.implicitWidth + 8
            implicitHeight: lineText.implicitHeight + 2
            radius: 3
            color: "#005f95" // MVG U6 blue
            StyledText {
                id: lineText
                anchors.centerIn: parent
                text: MvgDepartures.line
                color: "white"
                font.pixelSize: Appearance.font.pixelSize.smaller
                font.weight: Font.Bold
            }
        }

        StyledText {
            Layout.alignment: Qt.AlignVCenter
            font.pixelSize: Appearance.font.pixelSize.small
            color: Appearance.colors.colOnLayer1
            text: root.next ? (root.minutes === 0 ? Translation.tr("now") : `${root.minutes} min`) : "--"
        }
    }

    StyledPopup {
        hoverTarget: root

        Column {
            anchors.centerIn: parent
            spacing: 8

            StyledPopupHeaderRow {
                icon: "subway"
                label: MvgDepartures.stationName
            }
            Column {
                spacing: 4
                Repeater {
                    model: MvgDepartures.departures
                    delegate: StyledPopupValueRow {
                        required property var modelData
                        icon: "schedule"
                        label: `${Qt.formatTime(new Date(modelData.time), "hh:mm")} → ${modelData.destination}`
                        value: `${MvgDepartures.minutesUntil(modelData)} min` + (modelData.delay > 0 ? ` (+${modelData.delay})` : "") + ` · Gl. ${modelData.platform}`
                    }
                }
            }
        }
    }
}
