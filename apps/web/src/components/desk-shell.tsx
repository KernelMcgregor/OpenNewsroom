"use client";

import { Newspaper, Palette, Plus, Send } from "lucide-react";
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

function Count({ n }: { n: number }) {
  return n > 0 ? <SidebarMenuBadge>{n}</SidebarMenuBadge> : null;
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
          <Sidebar aria-label="Newsroom">
            <SidebarHeader className="px-4 pt-5 pb-2">
              <Link href="/" className="font-serif text-package-title">
                The Newsroom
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
                        <Count n={waiting(beat.beat)} />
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
            <SidebarFooter>
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton asChild isActive={path.startsWith("/styleguide")}>
                    <Link href="/styleguide" className="text-muted-foreground">
                      <Palette /> Style guide
                    </Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarFooter>
          </Sidebar>
          <SidebarInset className="min-h-svh min-w-0 bg-desk-surface">
            <div className="flex items-center gap-2 px-4 pt-3 md:hidden">
              <SidebarTrigger />
              <span className="font-serif text-headline">The Newsroom</span>
            </div>
            {children}
          </SidebarInset>
        </SidebarProvider>
      </TooltipProvider>
    </BeatNames.Provider>
  );
}
