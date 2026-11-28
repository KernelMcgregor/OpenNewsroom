"use client";

import { Inbox, Palette } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Pane } from "@/components/ui/pane";
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
} from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";

const DESK = [{ href: "/queue", label: "Queue", icon: Inbox }] as const;

/**
 * The app shell (style guide §7): Pane's sidebar and a regular-glass toolbar, over the one
 * backdrop field. Pages put their content on solid surfaces inside it.
 */
export function DeskShell({
  title,
  toolbar,
  waiting,
  children,
}: {
  title: string;
  toolbar?: ReactNode;
  /** stories waiting for a person, for the sidebar's badge */
  waiting?: number;
  children: ReactNode;
}) {
  const path = usePathname();
  return (
    <TooltipProvider>
      <SidebarProvider>
        <Sidebar collapsible="none" className="sticky top-0 h-svh">
          <SidebarHeader className="px-4 pt-5 text-headline">Newsroom</SidebarHeader>
          <SidebarContent>
            <SidebarGroup>
              <SidebarGroupLabel>Desk</SidebarGroupLabel>
              <SidebarMenu>
                {DESK.map(({ href, label, icon: Icon }) => (
                  <SidebarMenuItem key={href}>
                    <SidebarMenuButton asChild isActive={path.startsWith(href)}>
                      <Link href={href}>
                        <Icon /> {label}
                      </Link>
                    </SidebarMenuButton>
                    {href === "/queue" && waiting ? (
                      <SidebarMenuBadge>{waiting}</SidebarMenuBadge>
                    ) : null}
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroup>
            <SidebarGroup>
              <SidebarGroupLabel>Build</SidebarGroupLabel>
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton asChild isActive={path.startsWith("/styleguide")}>
                    <Link href="/styleguide">
                      <Palette /> Style guide
                    </Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarGroup>
          </SidebarContent>
        </Sidebar>
        <SidebarInset className="min-w-0 bg-transparent">
          <div className="sticky top-0 z-10 px-6 pt-4">
            <Pane
              variant="regular"
              radius={20}
              className="flex items-center justify-between gap-4 px-4 py-2"
            >
              <h1 className="text-headline">{title}</h1>
              <div className="flex items-center gap-3">{toolbar}</div>
            </Pane>
          </div>
          {children}
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  );
}
