# quartus/run_synthesis.tcl -- compile every revision of quartus/de1_soc.qpf and collect the reports
# (design 8 Quartus scaffolding; plan D3 -- this file supersedes the design's illustrative name
# `run_all.tcl`). NOT RUN on the development machine (Quartus is not installed there): every FPGA
# number in this repository is the literal TBM until this script has been executed on a machine with
# Quartus Prime (Lite or Standard, 20.1 or newer, Cyclone V device support).
#
# Usage (from the project root, so the ../data and ../results paths below resolve):
#     cd quartus
#     quartus_sh -t run_synthesis.tcl                      # every revision listed in de1_soc.qpf
#     quartus_sh -t run_synthesis.tcl dsp_top_baseline dsp_top_proposed   # a subset
#     quartus_sh -t run_synthesis.tcl -ladder             # the five Experiment F revisions only
# then, from the project root:
#     .venv/bin/python quartus/extract_reports.py          # fills results/tables/fpga_<revision>.csv,
#                                                          # final_comparison.csv, hybrid_grid_fpga.csv,
#                                                          # precision_fpga.csv (TBM where a report is missing)
#
# Per revision this script:
#   1. opens the project with that revision (project_open de1_soc -revision <rev>);
#   2. runs the full flow (execute_flow -compile = quartus_map, quartus_fit, quartus_asm, quartus_sta);
#   3. runs quartus_sta again in report mode so the Fmax summary and the setup slack of the slow
#      1100 mV 85 C model are in <rev>.sta.rpt (the Timing Analyzer's default report already contains
#      them; the explicit call makes the content independent of the GUI settings);
#   4. runs quartus_pow once with the default toggle rates (vectorless) and once per RTL-simulation
#      VCD found under ../data/rtl_output/<case>/<top>.vcd (written by
#      `python -m python.verify.run_all --vcd`, design 10.2) -- the per-case report is kept as
#      <rev>.pow.<case>.rpt so the contribution-3 power-vs-L plot can be filled per L;
#   5. copies <rev>.fit.summary, <rev>.sta.rpt, <rev>.map.rpt, <rev>.fit.rpt and every <rev>.pow*.rpt
#      from output_files/<rev>/ to ../results/reports/quartus/<rev>/ (what extract_reports.py parses).
#
# Power Analyzer caveat (design 8): the VCDs are RTL-level (iverilog, pre-synthesis node names).
# quartus_pow maps them onto the post-fit netlist by name; the fraction of nodes that actually receive
# a toggle rate is printed in the .pow.rpt confidence section and is reported by extract_reports.py as
# power_coverage_pct. Unmatched nodes fall back to the default toggle rate, so the dynamic-power
# figures are estimates whose confidence must be read together with that percentage.

package require ::quartus::project
package require ::quartus::flow

set project_name "de1_soc"
set ladder {dsp_top_baseline dsp_top_baseline_rt dsp_top_exp_hybrid_6_8_rt dsp_top_exp_opt_hybrid_rt dsp_top_proposed}

# ---- which revisions ------------------------------------------------------------------------
proc revisions_from_qpf {qpf} {
    set revs {}
    set fh [open $qpf r]
    while {[gets $fh line] >= 0} {
        if {[regexp {PROJECT_REVISION\s*=\s*"([^"]+)"} $line -> r]} { lappend revs $r }
    }
    close $fh
    return $revs
}

set requested $quartus(args)
if {[llength $requested] == 0} {
    set revs [revisions_from_qpf "$project_name.qpf"]
} elseif {[lindex $requested 0] eq "-ladder"} {
    set revs $ladder
} else {
    set revs $requested
}

# ---- helpers ----------------------------------------------------------------------------------
proc top_of_revision {rev} {
    # TOP_LEVEL_ENTITY of <rev>.qsf (the alias revisions baseline/proposed name a different top)
    set top $rev
    if {[file exists "$rev.qsf"]} {
        set fh [open "$rev.qsf" r]
        while {[gets $fh line] >= 0} {
            if {[regexp {TOP_LEVEL_ENTITY\s+(\S+)} $line -> t]} { set top $t }
        }
        close $fh
    }
    return $top
}

proc copy_reports {rev} {
    set src "output_files/$rev"
    set dst "../results/reports/quartus/$rev"
    file mkdir $dst
    foreach pat [list "$rev.fit.summary" "$rev.sta.rpt" "$rev.map.rpt" "$rev.fit.rpt" "$rev.pow*.rpt" "$rev.sta.summary" "$rev.map.summary"] {
        foreach f [glob -nocomplain -directory $src $pat] {
            file copy -force $f $dst
        }
    }
    post_message "run_synthesis: reports of $rev copied to $dst"
}


proc run_power {rev top} {
    set rpt "output_files/$rev/$rev.pow.rpt"
    set cfg "../rtl/precision/precision_config.sv"

    if {![file exists $cfg]} {
        error "run_synthesis: precision configuration not found: $cfg"
    }

    set cfg_mtime [file mtime $cfg]

    # First preserve the vectorless power report separately.
    if {[catch {
        qexec "quartus_pow $::project_name -c $rev --vcd_filter_glitches=on"
    } err]} {
        post_message -type warning "run_synthesis: vectorless power failed for $rev: $err"
    } elseif {[file exists $rpt]} {
        file copy -force $rpt "output_files/$rev/$rev.pow.vectorless.rpt"
    }
    set headline_tmp "output_files/$rev/$rev.pow.headline.tmp.rpt"
    set headline_saved 0

    # Process only VCDs newer than the selected precision configuration.
    foreach vcd [lsort [glob -nocomplain "../data/rtl_output/*/$top.vcd"]] {
        set case_dir [file tail [file dirname $vcd]]

        # Exclude archived backup directories.
        if {[string match "*.pre_timescale_backup" $case_dir]} {
            continue
        }

        # Exclude activity data generated before the current precision configuration.
        if {[file mtime $vcd] <= $cfg_mtime} {
            post_message -type warning "run_synthesis: skipping stale VCD $vcd"
            continue
        }

        set case $case_dir
        post_message "run_synthesis: quartus_pow $rev using fresh VCD $vcd"

        if {[catch {
            qexec "quartus_pow $::project_name -c $rev --input_vcd=$vcd --vcd_filter_glitches=on --output_epe=$rev.$case.epe.csv"
        } err]} {
            post_message -type warning "run_synthesis: VCD power failed for $rev / $case: $err"
            continue
        }

        if {[file exists $rpt]} {
            file copy -force $rpt "output_files/$rev/$rev.pow.$case.rpt"

            # Select the comparable headline VCD for the main extraction report.
            set headline_case ""
            switch -- $rev {
                dsp_top_baseline {
                    set headline_case "qam64_bw100_L16_base_cordic"
                }
                dsp_top_exp_opt_hybrid_rt {
                    set headline_case "qam64_bw100_L16_opt_hybrid"
                }
                dsp_top_proposed {
                    set headline_case "qam64_bw100_Q1_opt_hybrid"
                }
            }

            if {$case eq $headline_case} {
                file copy -force $rpt $headline_tmp
                set headline_saved 1
                post_message "run_synthesis: saved headline VCD power report for $rev: $case"
            }
        }
    }
    if {$headline_saved} {
        file copy -force $headline_tmp $rpt
        file delete -force $headline_tmp
        post_message "run_synthesis: restored headline power report for $rev"
    } else {
        post_message -type warning "run_synthesis: no headline VCD report selected for $rev"
    }
}


# ---- main loop --------------------------------------------------------------------------------
set failed {}
foreach rev $revs {
    if {![file exists "$rev.qsf"]} {
        post_message -type warning "run_synthesis: $rev.qsf missing, skipped (re-run python -m python.experiments.gen_wrappers)"
        lappend failed $rev
        continue
    }
    set top [top_of_revision $rev]
    post_message "run_synthesis: ===== revision $rev (top $top) ====="
    if {[catch {
        project_open $project_name -revision $rev
        # map + fit + asm + sta
        execute_flow -compile
        # explicit timing report (slow 1100mV 85C model Fmax / setup slack live in <rev>.sta.rpt)
        execute_module -tool sta -args "--do_report_timing"
        project_close
        run_power $rev $top
        copy_reports $rev
    } err]} {
        post_message -type error "run_synthesis: revision $rev FAILED: $err"
        lappend failed $rev
        catch {project_close}
    }
}

if {[llength $failed] > 0} {
    post_message -type error "run_synthesis: failed / skipped revisions: $failed"
    exit 1
}
post_message "run_synthesis: all [llength $revs] revisions compiled; now run  .venv/bin/python quartus/extract_reports.py  from the project root"
exit 0
