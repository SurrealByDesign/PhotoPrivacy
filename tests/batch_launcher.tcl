# Source in the test's private Tk library. Only the native pickers are supplied.
proc byName {name parent} {
    foreach child [winfo children $parent] {
        if {![winfo ismapped $child]} continue
        if {[winfo name $child] eq $name} {return $child}
        set found [byName $name $child]
        if {$found ne ""} {return $found}
    }
    return ""
}

proc pickFormat {tab format} {
    set settings [byName export_settings $tab]
    if {$settings eq ""} {error "Output settings not visible on the active tab"}
    $settings invoke
    update
    set dialog [byName output_settings .]
    set combo [byName output_format $dialog]
    $combo set $format
    event generate $combo <<ComboboxSelected>>
    update
    [byName apply_settings $dialog] invoke
    update
}

proc releaseScenario {stage} {
    set notebook [findWidget TNotebook]
    if {$stage eq "batch"} {
        $notebook select 3
        update
        rename tk_chooseDirectory {}
        proc tk_chooseDirectory {args} {return $::nextFolder}
        set recurse [findWidget TCheckbutton "Include subfolders"]
        $recurse invoke
        set ::nextFolder [file join $::env(PP_TEST_FOLDER) "Field collection"]
        button "Select folder…"
        set ::nextFolder [file join $::env(PP_TEST_FOLDER) Published]
        button "Choose destination…"
        pickFormat [$notebook select] "Match original format"
        waitFor {![[findWidget TButton "Start batch"] instate disabled]}
        button "Start batch"
        waitFor {[llength [glob -nocomplain -directory $::nextFolder photo-*]] == 3}
        waitFor {[findWidget TButton "Start another batch"] ne ""}
    } elseif {$stage eq "single-jpeg"} {
        button "Open photos…"
        set canvas [findWidget Canvas]
        waitFor {[llength [$canvas bbox preview_image]] == 4}
        button "Destination…"
        pickFormat [$notebook select] "JPEG"
        button "Review"
        waitFor {![[findWidget TButton "Save reviewed copy"] instate disabled]}
        button "Save reviewed copy"
        waitFor {[file exists [file join $::env(PP_TEST_FOLDER) photo-001.jpeg]]}
    } else {
        $notebook select 1
        update
        button "Edit metadata"
        button "Open photo…"
        waitFor {![[findWidget TButton "Add field"] instate disabled]}
        pickFormat [$notebook select] "Match original format"
        button "Add field"
        set field [findWidget TCombobox * [$notebook select]]
        $field set Description
        event generate $field <<ComboboxSelected>>
        update
        [findWidget Text * [$notebook select]] insert 1.0 {Essai · 東京}
        button "Apply field"
        button "Save edited copy"
        set dir [file dirname [file join $::env(PP_TEST_FOLDER) $::env(PP_TEST_OPEN_NAME)]]
        waitFor {[llength [glob -nocomplain -directory $dir photo-edited-*$::env(PP_TEST_EXT)]] == 1}
    }
}
# SPDX-License-Identifier: MPL-2.0
