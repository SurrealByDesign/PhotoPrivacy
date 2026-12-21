# Loaded only by the private Windows launcher test. Uses the production widgets.
proc namedControl {name {parent .}} {
    foreach child [winfo children $parent] {
        if {![winfo ismapped $child]} continue
        if {[winfo name $child] eq $name} {return $child}
        set found [namedControl $name $child]
        if {$found ne ""} {return $found}
    }
    return ""
}

proc typeQuery {field value} {
    focus -force $field
    $field delete 0 end
    $field insert 0 $value
    update
}

proc releaseScenario {stage} {
    if {[string match startup* $stage]} {
        update idletasks
        set timing [open [file join $::env(PP_TEST_FOLDER) "$stage.ready"] w]
        puts $timing [clock milliseconds]
        close $timing
        return
    }
    set notebook [findWidget TNotebook]
    $notebook select 1
    update
    button "Edit metadata"
    button "Open photo…"
    waitFor {![[findWidget TButton "Add field"] instate disabled]}
    button Location
    button "Find place…"
    set field [namedControl place_query]
    set lat [namedControl gps_latitude]
    set lon [namedControl gps_longitude]
    if {$field eq "" || $lat eq "" || $lon eq ""} {error "Location controls unavailable"}
    if {$stage eq "located"} {
        foreach query {Athens Lebanon Lebannon {Lebanon MO}} {
            typeQuery $field $query
            waitFor {[set tree [namedControl place_results]] ne "" && [llength [$tree children {}]] > 0}
            set first [lindex [$tree children {}] 0]
            if {$query eq "Lebanon MO" && ![string match -nocase *Missouri* [$tree item $first -values]]} {
                error "Qualified suggestions did not update: [$tree item $first -values]"
            }
            if {$query eq "Lebannon" && ![string match -nocase *Lebanon* [$tree item $first -values]]} {
                error "Typo did not resolve to Lebanon"
            }
            if {[$lat get] ne "" || [$lon get] ne ""} {error "Browsing changed the coordinates"}
            if {$query ne "Lebanon MO"} {
                event generate $field <Escape>
                update
                if {[namedControl place_results] ne "" || ![winfo viewable $field]} {error "Escape did not dismiss only the list"}
            }
        }
        event generate $field <Down>
        event generate $field <Return>
        update
        if {double([$lat get]) != double($::env(PP_TEST_LAT)) ||
            double([$lon get]) != double($::env(PP_TEST_LON))} {
            error "Visible coordinates differ from the selected catalog record"
        }
        set output photo-edited-001.png
    } elseif {$stage eq "cleared"} {
        if {double([$lat get]) != double($::env(PP_TEST_LAT)) ||
            double([$lon get]) != double($::env(PP_TEST_LON))} {error "Reopened GPS values differ"}
        [namedControl clear_location] invoke
        if {[$lat get] ne "" || [$lon get] ne ""} {error "Clear left a coordinate"}
        set output photo-edited-002.png
    } else {
        error "Unknown test stage: $stage"
    }
    button "Apply to fields"
    button "Save edited copy"
    waitFor {[file exists [file join $::env(PP_TEST_FOLDER) $output]]}
}
# SPDX-License-Identifier: MPL-2.0
