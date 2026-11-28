"use client";

import { CheckCircle2, FileText, Inbox, Newspaper, Search, Settings, Sparkles } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import {
  NavigationMenu,
  NavigationMenuItem,
  NavigationMenuLink,
  NavigationMenuList,
} from "@/components/ui/navigation-menu";
import { Pane } from "@/components/ui/pane";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Progress } from "@/components/ui/progress";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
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
import { Slider } from "@/components/ui/slider";
import { Toaster } from "@/components/ui/sonner";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Text } from "@/components/ui/text";
import { Textarea } from "@/components/ui/textarea";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";

const VARIANTS = ["thin", "regular", "thick"] as const;

const STATUS = [
  {
    name: "Verified / pass",
    token: "--status-verified",
    text: "--status-verified-text",
    light: "#34c759",
  },
  {
    name: "Needs review",
    token: "--status-review",
    text: "--status-review-text",
    light: "#ff9500",
  },
  {
    name: "Blocked / error",
    token: "--status-blocked",
    text: "--status-blocked-text",
    light: "#ff3b30",
  },
  {
    name: "Agent working",
    token: "--status-active",
    text: "--pane-accent-text",
    light: "var(--primary)",
  },
] as const;

const TYPE_SCALE = [
  { role: "Large title (page)", className: "text-large-title", spec: "34 / 41 · 700" },
  { role: "Title", className: "text-title", spec: "22 / 28 · 700" },
  { role: "Headline (card title)", className: "text-headline", spec: "17 / 22 · 600" },
  { role: "Body (UI)", className: "text-body", spec: "15 / 20 · 400" },
  { role: "Article body", className: "font-serif text-article", spec: "serif · 18 / 29 · 400" },
  { role: "Footnote / meta", className: "text-footnote", spec: "13 / 18 · 400" },
  { role: "Caption", className: "text-caption", spec: "12 / 16 · 500" },
  { role: "Masthead", className: "font-serif text-masthead", spec: "serif · 52 / 56 · 700" },
  { role: "Lead headline", className: "font-serif text-lead", spec: "serif · 34 / 40 · 700" },
  { role: "Row title", className: "font-serif text-row-title", spec: "serif · 19 / 25 · 600" },
  {
    role: "Package title",
    className: "font-serif text-package-title",
    spec: "serif · 22 / 28 · 700",
  },
  { role: "Rail title", className: "font-serif text-rail-title", spec: "serif · 17 / 23 · 600" },
  { role: "Dek", className: "font-serif text-dek", spec: "serif · 18 / 27 · 400" },
  { role: "SECTION LABEL", className: "text-section-label", spec: "12 / 16 · 700 · caps" },
  { role: "KICKER", className: "text-kicker text-muted-foreground", spec: "11 / 14 · 600 · caps" },
] as const;

/** A status chip: the dot carries the meaning, the words say it. */
function StatusChip({ label, token }: { label: string; token: string }) {
  return (
    <Badge>
      <span aria-hidden className="size-2 rounded-full" style={{ background: `var(${token})` }} />
      {label}
    </Badge>
  );
}

const BEAT_DOTS = ["bg-beat-1", "bg-beat-2", "bg-beat-3", "bg-beat-4", "bg-beat-5"] as const;

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-4">
      <h2 className="text-title">{title}</h2>
      {children}
    </section>
  );
}

export default function StyleguidePage() {
  const [command, setCommand] = useState(false);

  return (
    <TooltipProvider>
      <SidebarProvider>
        <Sidebar collapsible="none" className="h-svh sticky top-0">
          <SidebarHeader className="px-4 pt-5 text-headline">Newsroom</SidebarHeader>
          <SidebarContent>
            <SidebarGroup>
              <SidebarGroupLabel>Desk</SidebarGroupLabel>
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton isActive>
                    <Newspaper /> Today
                  </SidebarMenuButton>
                </SidebarMenuItem>
                <SidebarMenuItem>
                  <SidebarMenuButton>
                    <Inbox /> Queue
                  </SidebarMenuButton>
                  <SidebarMenuBadge>4</SidebarMenuBadge>
                </SidebarMenuItem>
                <SidebarMenuItem>
                  <SidebarMenuButton>
                    <Sparkles /> Assign
                  </SidebarMenuButton>
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarGroup>
            <SidebarGroup>
              <SidebarGroupLabel>Beats</SidebarGroupLabel>
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton>
                    <FileText /> city-hall
                  </SidebarMenuButton>
                </SidebarMenuItem>
                <SidebarMenuItem>
                  <SidebarMenuButton>
                    <Settings /> Settings
                  </SidebarMenuButton>
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarGroup>
          </SidebarContent>
        </Sidebar>

        <SidebarInset className="bg-transparent">
          {/* Top toolbar: regular glass. */}
          <div className="sticky top-0 z-10 px-6 pt-4">
            <Pane
              variant="regular"
              radius={20}
              className="flex items-center justify-between gap-4 px-4 py-2"
            >
              <h1 className="text-headline">Style guide</h1>
              <div className="flex items-center gap-3">
                <Badge variant="default">
                  <span aria-hidden className="size-2 rounded-full bg-status-active" />3 agents
                  researching · next sweep 14:00
                </Badge>
              </div>
            </Pane>
          </div>

          <main className="flex flex-col gap-12 px-6 py-8">
            <div className="flex flex-col gap-2">
              <p className="text-large-title">Pane on the newsroom desk</p>
              <p className="text-body text-muted-foreground">
                Every installed Pane component, the glass weights, the tokens and the type scale.
                Glass is for chrome; anything read at length sits on a solid surface.
              </p>
            </div>

            <Section title="Glass weights">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                {VARIANTS.map((variant) => (
                  <Pane
                    key={variant}
                    variant={variant}
                    radius={24}
                    className="flex h-36 flex-col justify-between p-5"
                  >
                    <span className="text-headline capitalize">{variant}</span>
                    <span className="text-footnote">
                      {variant === "thin" && "Floating pills, status chips, small icon buttons"}
                      {variant === "regular" && "Sidebar, toolbars, tabs, popovers, menus"}
                      {variant === "thick" && "Bottom action bars, the command bar, pitch cards"}
                    </span>
                  </Pane>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-6">
                {VARIANTS.map((variant) => (
                  <Text key={variant} as="span" variant={variant} className="text-title">
                    {`Glass text · ${variant}`}
                  </Text>
                ))}
              </div>
              <p className="text-footnote text-muted-foreground">
                Glass text is for a headline over imagery: over the plain backdrop it fades, and
                with reduced transparency it turns solid. Never for body copy.
              </p>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                {VARIANTS.map((variant) => (
                  <Card key={variant} variant={variant}>
                    <CardHeader>
                      <CardTitle>Card · {variant}</CardTitle>
                      <CardDescription>Chrome only: a pitch card is thick.</CardDescription>
                    </CardHeader>
                  </Card>
                ))}
              </div>
            </Section>

            <Section title="Buttons and badges">
              <div className="flex flex-wrap items-center gap-3">
                <Button variant="prominent">Approve</Button>
                <Button>Edit</Button>
                <Button variant="ghost">Send back</Button>
                <Button variant="destructive" tinted>
                  Reject
                </Button>
                <Button variant="inverted">Inverted</Button>
                <Button variant="prominent" tinted>
                  Tinted
                </Button>
                <Button size="sm">Small</Button>
                <Button size="lg">Large</Button>
                <Button size="icon" aria-label="Search">
                  <Search />
                </Button>
                <Button disabled>Disabled</Button>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <Badge>Default</Badge>
                <Badge variant="prominent">Prominent</Badge>
                <Badge variant="inverted">Inverted</Badge>
                <Badge variant="destructive">Destructive</Badge>
                <StatusChip label="Verified" token="--status-verified" />
                <StatusChip label="Needs review" token="--status-review" />
                <StatusChip label="Blocked" token="--status-blocked" />
                <StatusChip label="Agent working" token="--status-active" />
              </div>
            </Section>

            <Section title="Controls">
              <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
                <div className="flex flex-col gap-4">
                  <Input placeholder="Research a topic…" aria-label="Topic" />
                  <Textarea placeholder="Why are you sending this back?" aria-label="Reason" />
                  <Select defaultValue="queue">
                    <SelectTrigger aria-label="Approval mode">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="queue">Queue: a person approves</SelectItem>
                      <SelectItem value="auto">Auto: clean stories publish</SelectItem>
                    </SelectContent>
                  </Select>
                  <Slider defaultValue={[4]} max={12} aria-label="Stories per day" />
                  <Progress value={62} aria-label="Sweep progress" />
                </div>
                <div className="flex flex-col gap-4">
                  <div className="flex items-center gap-3">
                    <Switch id="sg-briefs" defaultChecked />
                    <label htmlFor="sg-briefs">Single-source briefs</label>
                  </div>
                  <div className="flex items-center gap-3">
                    <Checkbox id="sg-full-text" defaultChecked />
                    <label htmlFor="sg-full-text">Read full articles</label>
                  </div>
                  <RadioGroup defaultValue="medium" className="flex gap-4" aria-label="Trust">
                    {["high", "medium", "low"].map((trust) => (
                      <div key={trust} className="flex items-center gap-2 capitalize">
                        <RadioGroupItem id={`sg-trust-${trust}`} value={trust} />
                        <label htmlFor={`sg-trust-${trust}`}>{trust}</label>
                      </div>
                    ))}
                  </RadioGroup>
                  <ToggleGroup defaultValue="all" aria-label="Section">
                    <ToggleGroupItem value="all">All</ToggleGroupItem>
                    <ToggleGroupItem value="sport">Sport</ToggleGroupItem>
                    <ToggleGroupItem value="local">Local</ToggleGroupItem>
                  </ToggleGroup>
                  <Tabs defaultValue="sources">
                    <TabsList>
                      <TabsTrigger value="sources">Sources</TabsTrigger>
                      <TabsTrigger value="claims">Claims</TabsTrigger>
                      <TabsTrigger value="publishing">Publishing</TabsTrigger>
                    </TabsList>
                    <TabsContent value="sources" className="text-footnote pt-2">
                      Two outlets, both read in full.
                    </TabsContent>
                    <TabsContent value="claims" className="text-footnote pt-2">
                      Five claims, all checked.
                    </TabsContent>
                    <TabsContent value="publishing" className="text-footnote pt-2">
                      Site and X.
                    </TabsContent>
                  </Tabs>
                </div>
              </div>
            </Section>

            <Section title="Overlays and menus">
              <div className="flex flex-wrap items-center gap-3">
                <Dialog>
                  <DialogTrigger asChild>
                    <Button>Dialog</Button>
                  </DialogTrigger>
                  <DialogContent>
                    <DialogHeader>
                      <DialogTitle>Approve despite problems?</DialogTitle>
                      <DialogDescription>
                        The verifier still flags two claims. Your name goes on the record.
                      </DialogDescription>
                    </DialogHeader>
                    <DialogFooter>
                      <Button variant="destructive" tinted>
                        Approve anyway
                      </Button>
                    </DialogFooter>
                  </DialogContent>
                </Dialog>
                <Sheet>
                  <SheetTrigger asChild>
                    <Button>Sheet</Button>
                  </SheetTrigger>
                  <SheetContent>
                    <SheetHeader>
                      <SheetTitle>Inspector</SheetTitle>
                      <SheetDescription>
                        Sources, claims, media, package and publishing.
                      </SheetDescription>
                    </SheetHeader>
                  </SheetContent>
                </Sheet>
                <Popover>
                  <PopoverTrigger asChild>
                    <Button>Popover</Button>
                  </PopoverTrigger>
                  <PopoverContent className="text-footnote">
                    MMA Fighting · medium trust · read in full
                  </PopoverContent>
                </Popover>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button>Tooltip</Button>
                  </TooltipTrigger>
                  <TooltipContent>Two independent outlets</TooltipContent>
                </Tooltip>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button>Menu</Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent>
                    <DropdownMenuItem>Open story file</DropdownMenuItem>
                    <DropdownMenuItem>Copy link</DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem variant="destructive">Reject</DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
                <Button onClick={() => setCommand(true)}>Command (⌘K)</Button>
                <Button
                  onClick={() => toast("Story approved", { description: "Published to the site." })}
                >
                  Toast
                </Button>
                <NavigationMenu>
                  <NavigationMenuList>
                    <NavigationMenuItem>
                      <NavigationMenuLink href="#">Today</NavigationMenuLink>
                    </NavigationMenuItem>
                    <NavigationMenuItem>
                      <NavigationMenuLink href="#">Queue</NavigationMenuLink>
                    </NavigationMenuItem>
                  </NavigationMenuList>
                </NavigationMenu>
              </div>
              <CommandDialog open={command} onOpenChange={setCommand}>
                <CommandInput placeholder="Research a topic…" />
                <CommandList>
                  <CommandEmpty>Nothing yet.</CommandEmpty>
                  <CommandGroup heading="Assign">
                    <CommandItem>The transit budget</CommandItem>
                    <CommandItem>Who replaces the parks director</CommandItem>
                  </CommandGroup>
                </CommandList>
              </CommandDialog>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <Alert>
                  <CheckCircle2 />
                  <AlertTitle>Sweep finished</AlertTitle>
                  <AlertDescription>
                    14 candidates, 4 written, 10 waiting for tomorrow's cap.
                  </AlertDescription>
                </Alert>
                <div className="flex items-center gap-3">
                  <Avatar>
                    <AvatarFallback>RB</AvatarFallback>
                  </Avatar>
                  <span className="text-footnote text-muted-foreground">
                    Approved by you, 14:05
                  </span>
                </div>
              </div>
              <Accordion type="single" collapsible className="desk-solid rounded-panel px-4">
                <AccordionItem value="scout">
                  <AccordionTrigger>Scout · 24 articles read · 12s</AccordionTrigger>
                  <AccordionContent className="text-footnote">
                    Ten feeds, full text from each outlet's own site.
                  </AccordionContent>
                </AccordionItem>
                <AccordionItem value="verify">
                  <AccordionTrigger>Verify · 5 claims · 41s</AccordionTrigger>
                  <AccordionContent className="text-footnote">
                    Each claim against the passages it cites.
                  </AccordionContent>
                </AccordionItem>
              </Accordion>
            </Section>

            <Section title="Tokens">
              <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
                <div className="desk-solid rounded-content flex flex-col gap-2 p-4">
                  <span
                    aria-hidden
                    className="h-10 rounded-group"
                    style={{ background: "var(--primary)" }}
                  />
                  <span className="text-footnote">Accent · --primary</span>
                  <span className="text-caption text-muted-foreground">#007aff</span>
                </div>
                {STATUS.map((s) => (
                  <div key={s.token} className="desk-solid rounded-content flex flex-col gap-2 p-4">
                    <span
                      aria-hidden
                      className="h-10 rounded-group"
                      style={{ background: `var(${s.token})` }}
                    />
                    <span className="text-footnote" style={{ color: `var(${s.text})` }}>
                      {s.name}
                    </span>
                    <span className="text-caption text-muted-foreground">
                      {s.token} · {s.light}
                    </span>
                  </div>
                ))}
              </div>
              <div className="desk-solid rounded-panel flex flex-col divide-y divide-border">
                {TYPE_SCALE.map((t) => (
                  <div key={t.role} className="flex items-baseline justify-between gap-4 px-5 py-3">
                    <span className={t.className}>{t.role}</span>
                    <span className="text-caption text-muted-foreground">{t.spec}</span>
                  </div>
                ))}
              </div>
              <div className="flex flex-wrap gap-4">
                <div className="desk-solid rounded-content p-4 text-footnote">
                  Content card · 16px
                </div>
                <div className="desk-solid rounded-panel p-4 text-footnote">Page panel · 20px</div>
                <div className="desk-solid rounded-group p-4 text-footnote">
                  Settings group · 12px
                </div>
              </div>
            </Section>

            <Section title="Solid article panel">
              <article className="desk-solid rounded-panel mx-auto w-full max-w-article px-8 py-10">
                <p className="text-footnote text-muted-foreground">
                  Breaking · city-hall · 2 sources
                </p>
                <h3 className="mt-2 font-serif text-large-title">
                  Council delays transit budget vote to March 12
                </h3>
                <p className="mt-2 font-serif text-dek text-muted-foreground">
                  The plan cleared committee 7-2 last week.
                </p>
                <div className="mt-6 flex flex-col gap-4 font-serif text-article">
                  <p>
                    <span className="underline decoration-status-verified decoration-2 underline-offset-4">
                      The full council vote on the transit budget moves to March 12
                    </span>
                    , the council said on Monday.{" "}
                    <span className="underline decoration-status-review decoration-2 underline-offset-4">
                      The plan cleared the Budget and Finance Committee 7-2 last week
                    </span>
                    .
                  </p>
                  <p>
                    “We're not done yet,” Mayor Maria Alvarez wrote.{" "}
                    <span className="underline decoration-status-blocked decoration-2 underline-offset-4">
                      She called the delay a victory
                    </span>
                    .
                  </p>
                </div>
              </article>
            </Section>

            <Section title="Editorial (§10)">
              <div className="flex flex-col bg-desk-surface px-10 pt-10 pb-12">
                <header className="masthead-rule flex flex-wrap items-end gap-4 pb-4">
                  <div>
                    <p className="text-kicker uppercase text-muted-foreground">
                      Friday, November 27 · All beats
                    </p>
                    <h3 className="mt-2 font-serif text-masthead">Today&apos;s lineup</h3>
                  </div>
                </header>
                <h4 className="section-rule mt-7 flex items-baseline gap-2 pt-3 text-section-label uppercase text-status-review-text">
                  Needs you{" "}
                  <span className="font-medium normal-case tracking-normal text-muted-foreground">
                    2
                  </span>
                </h4>
                <article className="hairline pt-4 pb-5">
                  <p className="flex items-center gap-2 text-kicker uppercase text-muted-foreground">
                    <span aria-hidden className="size-2 rounded-full bg-status-review" />
                    City Hall · Breaking · 1 claim needs a second source
                  </p>
                  <p className="mt-2 font-serif text-lead">
                    Council delays transit budget vote to March 12
                  </p>
                  <p className="mt-3 font-serif text-dek text-muted-foreground">
                    The plan cleared committee 7-2 last week. Riders&apos; groups had asked for more
                    time.
                  </p>
                </article>
                <div className="hairline py-4">
                  <p className="text-kicker uppercase text-muted-foreground">City Hall · Brief</p>
                  <p className="mt-1 font-serif text-row-title">
                    Mayor calls the delay a victory for riders
                  </p>
                </div>
                <div className="mt-8 grid gap-6 sm:grid-cols-2">
                  <div className="section-rule pt-3">
                    <p className="text-section-label uppercase">Rail</p>
                    <p className="mt-3 font-serif text-package-title">The transit budget</p>
                    <p className="mt-2 font-serif text-rail-title">
                      Riders&apos; groups ask to speak
                    </p>
                  </div>
                  <div className="section-rule pt-3">
                    <p className="text-section-label uppercase">Beats</p>
                    <ul className="mt-3 flex flex-col gap-2 text-footnote">
                      {BEAT_DOTS.map((dot, i) => (
                        <li key={dot} className="flex items-center gap-2">
                          <span aria-hidden className={`size-2 rounded-full ${dot}`} />
                          Beat {i + 1}
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              </div>
            </Section>
          </main>
        </SidebarInset>
      </SidebarProvider>
      <Toaster />
    </TooltipProvider>
  );
}
