"use client";

import { Settings as Gear, Newspaper, Plus, Send } from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import type { ReactNode } from "react";
import { BeatNames } from "@/components/beat-names";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { listBeats, listStories } from "@/lib/api";
import type { StorySummary } from "@/lib/api-types";
import { beatDot } from "@/lib/desk";
import { useLoad } from "@/lib/load";
import { cn } from "@/lib/utils";

function Count({ n, className }: { n: number; className?: string }) {
  return n > 0 ? <SidebarMenuBadge className={className}>{n}</SidebarMenuBadge> : null;
}

/**
 * The app shell (style guide §7, §10): Pane's glass sidebar with the desk's pages and its beats,
 * each with the number of stories waiting. Pages are a white sheet beside it: no toolbar, no
 * cards. `refresh` changes after an action, so the counts follow it.
 */
export function DeskShell({ children, refresh = 0 }: { children: ReactNode; refresh?: number }) {
  const path = usePathname();
  const chosen = useSearchParams().get("beat");
  const beats = useLoad(listBeats, []);
  const queued = useLoad(() => listStories("queued", { limit: 500 }), [refresh]);
  const waiting = (beat?: string): number =>
    queued.state === "ready"
      ? queued.value.filter((s: StorySummary) => !beat || s.beat === beat).length
      : 0;
  const beatList = beats.state === "ready" ? beats.value : [];
  const slugs = beatList.map((b) => b.beat);

  return (
    <BeatNames.Provider value={Object.fromEntries(beatList.map((b) => [b.beat, b.name]))}>
      <TooltipProvider>
        <SidebarProvider>
          <Sidebar aria-label="Open Newsroom">
            <SidebarHeader className="px-4 pt-5 pb-2">
              <Link href="/" className="font-masthead text-wordmark">
                Open Newsroom
              </Link>
            </SidebarHeader>
            <SidebarContent>
              <SidebarGroup>
                <SidebarMenu>
                  <SidebarMenuItem>
                    <SidebarMenuButton asChild isActive={path === "/" && !chosen}>
                      <Link href="/">
                        <Newspaper /> Today
                      </Link>
                    </SidebarMenuButton>
                    <Count n={waiting()} />
                  </SidebarMenuItem>
                  <SidebarMenuItem>
                    <SidebarMenuButton asChild isActive={path.startsWith("/published")}>
                      <Link href="/published">
                        <Send /> Published
                      </Link>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                </SidebarMenu>
              </SidebarGroup>
              {beats.state === "ready" ? (
                <SidebarGroup>
                  <SidebarGroupLabel>Beats</SidebarGroupLabel>
                  <SidebarMenu>
                    {beatList.map((beat) => (
                      <SidebarMenuItem key={beat.beat}>
                        <SidebarMenuButton asChild isActive={path === "/" && chosen === beat.beat}>
                          <Link href={`/?beat=${encodeURIComponent(beat.beat)}`}>
                            <span
                              aria-hidden
                              className={cn(
                                "mx-1 size-2 shrink-0 rounded-full",
                                beatDot(slugs, beat.beat),
                              )}
                            />
                            {beat.name}
                          </Link>
                        </SidebarMenuButton>
                        {/* The beat's settings (ADR 0067) take the count's place on hover or
                            focus; on touch screens, with no hover, they sit side by side. */}
                        <Count
                          n={waiting(beat.beat)}
                          className="end-7 md:end-1 md:group-focus-within/menu-item:opacity-0 md:group-hover/menu-item:opacity-0"
                        />
                        <SidebarMenuAction asChild showOnHover>
                          <Link
                            href={`/beats/settings?beat=${encodeURIComponent(beat.beat)}`}
                            aria-label={`${beat.name} settings`}
                          >
                            <Gear />
                          </Link>
                        </SidebarMenuAction>
                      </SidebarMenuItem>
                    ))}
                    <SidebarMenuItem>
                      <SidebarMenuButton asChild isActive={path.startsWith("/beats/new")}>
                        <Link href="/beats/new" className="text-muted-foreground">
                          <Plus /> Add a beat
                        </Link>
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  </SidebarMenu>
                </SidebarGroup>
              ) : null}
            </SidebarContent>
            <SidebarFooter className="pb-4">
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton asChild isActive={path.startsWith("/settings")}>
                    <Link href="/settings">
                      <Gear /> Settings
                    </Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarFooter>
          </Sidebar>
          <SidebarInset className="min-h-svh min-w-0 bg-desk-surface">
            <div className="flex items-center gap-2 px-4 pt-3 md:hidden">
              <SidebarTrigger />
              <span className="font-masthead text-title font-normal">Open Newsroom</span>
            </div>
            {children}
          </SidebarInset>
        </SidebarProvider>
      </TooltipProvider>
    </BeatNames.Provider>
  );
}
