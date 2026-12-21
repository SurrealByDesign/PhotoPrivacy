# Only sourced by the two temporary Tk runtimes created by launcher_workflow.py.
# Drive visible controls and canvas events, supplying the two native picker results.
proc findWidget {class {label *} {parent .}} {
    foreach w [winfo children $parent] {
        if {![winfo ismapped $w]} continue
        if {$label eq "All metadata" && [winfo class $w] eq "TCheckbutton" &&
            [$w cget -text] eq "Show source tags"} {return $w}
        if {$label eq "Save clean copies" && [winfo class $w] eq "TButton" &&
            [regexp {^(Choose destination…|Save clean copy|Save [0-9]+ clean copies)$} [$w cget -text]]} {return $w}
        if {[winfo class $w] eq $class && ($label eq "*" ||
                (![catch {$w cget -text} text] && [string trim $text] eq $label))} {return $w}
        set child [findWidget $class $label $w]
        if {$child ne ""} {return $child}
    }
    return ""
}
proc waitFor {condition} {
    set start [clock milliseconds]
    while {![uplevel 1 [list expr $condition]]} {
        if {[clock milliseconds]-$start > 12000} {error "Timed out waiting for $condition"}
        after 20
        update
    }
}
proc button {name} {
    set w [findWidget TButton $name]
    if {$w eq "" || [$w instate disabled]} {error "Button unavailable: $name"}
    $w invoke
    update
}
proc gesture {x0 y0 x1 y1} {
    set c [findWidget Canvas]
    event generate $c <ButtonPress-1> -x $x0 -y $y0
    if {$x0 != $x1 || $y0 != $y1} {event generate $c <B1-Motion> -x $x1 -y $y1}
    event generate $c <ButtonRelease-1> -x $x1 -y $y1
    update
}
proc fitPoint {x y} {
    lassign [[findWidget Canvas] bbox preview_image] l t r b
    return [list [expr {round($l+($r-$l)*$x/2048.0)}] [expr {round($t+($b-$t)*$y/1120.0)}]]
}
proc smokeClean {} {
    button "Open photos…"
    set canvas [findWidget Canvas]
    waitFor {[llength [$canvas bbox preview_image]] == 4}
    button "Destination…"
    button Crop
    # Use a real, scaled preview with an integral banner boundary.
    for {set i 0} {$i<80} {incr i} {
        wm geometry . "[expr {1210+$i}]x[expr {735+$i}]+10+10"
        update
        lassign [$canvas bbox preview_image] l t r b
        if {($b-$t)%8==0} break
    }
    if {$i==80} {error "Unable to align banner boundary"}
    gesture $l [expr {$t+($b-$t)/8}] $r $b
    button Apply
    button Rectangle
    gesture {*}[fitPoint 150 569] {*}[fitPoint 720 663]
    button Apply
    button Stamp
    set spin [findWidget TSpinbox]
    $spin set 225
    gesture {*}[fitPoint 443 406] {*}[fitPoint 443 406]
    button Brush
    [findWidget TSpinbox] set 65
    gesture {*}[fitPoint 943 421] {*}[fitPoint 1630 421]
    gesture {*}[fitPoint 932 579] {*}[fitPoint 1390 579]
    # Zoom anchored on the tiny employee ID and pan the actual canvas.
    lassign [fitPoint 1126 688] x y
    event generate $canvas <MouseWheel> -delta 600 -x $x -y $y
    update
    event generate $canvas <ButtonPress-2> -x $x -y $y
    event generate $canvas <B2-Motion> -x [expr {$x+10}] -y $y
    event generate $canvas <ButtonRelease-2> -x [expr {$x+10}] -y $y
    update
    button Rectangle
    gesture [expr {$x-195}] [expr {$y-24}] [expr {$x+210}] [expr {$y+30}]
    button Apply
    button Undo
    button Undo
    button Redo
    button Redo
    button "Rotate right"
    button Review
    set summary [findWidget Text]
    waitFor {[string match -nocase *thumbnail* [$summary get 1.0 end]]}
    button "Save reviewed copy"
    waitFor {[file exists [file join $::env(PP_TEST_FOLDER) photo-001.png]]}
    waitFor {[string match -nocase *verified* [$summary get 1.0 end]]}
}
proc smokeFresh {} {
    button "Open photos…"
    set canvas [findWidget Canvas]
    waitFor {[llength [$canvas bbox preview_image]] == 4}
    if {![[findWidget TButton Undo] instate disabled]} {error "Reopened a redaction with undo history"}
    set notebook [findWidget TNotebook]
    $notebook select 1
    update
    button "Edit metadata"
    button "Open photo…"
    waitFor {![[findWidget TButton "Add field"] instate disabled]}
    button "Add field"
    # Scope the field picker to the editor; the header also has an appearance picker.
    set field [findWidget TCombobox * [$notebook select]]
    $field set Description
    event generate $field <<ComboboxSelected>>
    update
    [findWidget Text * [$notebook select]] insert 1.0 {Team directory · révision privée · 東京}
    button "Apply field"
    button "Save edited copy"
    waitFor {[file exists [file join $::env(PP_TEST_FOLDER) photo-edited-001.png]]}
}
proc launcherScenario {} {
    rename tk_getOpenFile nativePhotoPicker
    proc tk_getOpenFile {args} {
        set name [expr {$::env(PP_TEST_STAGE) eq "clean" ? "employee-directory.png" : "moved-clean.png"}]
        if {[info exists ::env(PP_TEST_OPEN_NAME)]} {set name $::env(PP_TEST_OPEN_NAME)}
        set path [file join $::env(PP_TEST_FOLDER) $name]
        if {[lsearch -exact $args -multiple] >= 0} {return [list $path]}
        return $path
    }
    rename tk_chooseDirectory nativeDestinationPicker
    proc tk_chooseDirectory {args} {return $::env(PP_TEST_FOLDER)}
    set result OK
    if {[catch {
        switch -- $::env(PP_TEST_STAGE) {
            clean {smokeClean}
            fresh {smokeFresh}
            default {releaseScenario $::env(PP_TEST_STAGE)}
        }
    } message opts]} {set result [dict get $opts -errorinfo]}
    set resultFile [file join $::env(PP_TEST_FOLDER) "$::env(PP_TEST_STAGE).result"]
    set channel [open ${resultFile}.tmp w]
    fconfigure $channel -encoding utf-8
    puts $channel "[pid]\n$result"
    close $channel
    file rename ${resultFile}.tmp $resultFile
    after idle [wm protocol . WM_DELETE_WINDOW]
}
# Widget creation and first layout can exceed a fixed sleep on busy desktops.
proc startWhenReady {} {
    set open [findWidget TButton "Open photos…"]
    if {$open eq "" || ![winfo viewable $open]} {
        after 40 startWhenReady
        return
    }
    if {![string match startup* $::env(PP_TEST_STAGE)] && [findWidget TButton "Redact & Clean"] ne ""} {button "Redact & Clean"}
    after idle launcherScenario
}
if {[string match startup* $::env(PP_TEST_STAGE)]} {
    after idle startWhenReady
} else {
    after 100 startWhenReady
}
# SPDX-License-Identifier: MPL-2.0
