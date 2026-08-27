"use client";

import { useCallback, useEffect, useRef } from "react";
import { Application, Assets, Container, Graphics, Rectangle, Sprite, Texture } from "pixi.js";

import type { BaselineBundle, EngineSnapshot, LensId, ToolId } from "@/types/simulation";

interface HeatWorldProps {
  baseline: BaselineBundle;
  field: Float32Array;
  lens: LensId;
  snapshot: EngineSnapshot;
  selectedCell: number;
  activeTool: ToolId | null;
  backgroundUrl: string;
  spriteSheetUrl: string;
  spriteIndexes: Record<ToolId, number>;
  onHover: (cell: number | null) => void;
  onSelect: (cell: number) => void;
  onCommit: (tool: ToolId, cell: number) => void;
}

interface PixiRefs {
  app: Application;
  heatTexture: Texture;
  heatSprite: Sprite;
  marker: Graphics;
  placements: Container;
  sheet: Texture;
}

function lensValues(baseline: BaselineBundle, field: Float32Array, lens: LensId): Float32Array {
  if (lens === "thermal") return field;
  const count = baseline.grid.w * baseline.grid.h;
  const values = new Float32Array(count);
  for (let cell = 0; cell < count; cell += 1) {
    const fingerprintOffset = cell * 5;
    if (lens === "radiation") values[cell] = baseline.fields.fingerprints[fingerprintOffset] ?? 0;
    if (lens === "airflow") values[cell] = 1 - (baseline.fields.fingerprints[fingerprintOffset + 3] ?? 0);
    if (lens === "exposure") {
      const stress = Math.max(0, (baseline.fields.utci_k[cell] ?? 299.15) - 299.15);
      values[cell] = (baseline.fields.population[cell] ?? 0) * stress;
    }
    if (lens === "regret") {
      let best = 0;
      for (let tool = 0; tool < 5; tool += 1) {
        const value = baseline.fields.tool_exposure[tool * count + cell];
        if (typeof value === "number" && Number.isFinite(value)) best = Math.max(best, -value);
      }
      values[cell] = best;
    }
  }
  return values;
}

function paintHeatmap(
  context: CanvasRenderingContext2D,
  values: Float32Array,
  width: number,
  height: number,
  lens: LensId,
): void {
  let min = Number.POSITIVE_INFINITY;
  let max = Number.NEGATIVE_INFINITY;
  for (const value of values) {
    if (!Number.isFinite(value)) continue;
    min = Math.min(min, value);
    max = Math.max(max, value);
  }
  const range = Math.max(0.0001, max - min);
  const image = context.createImageData(width, height);
  const palette = lens === "airflow"
    ? [[27, 104, 148], [51, 169, 180], [178, 218, 179], [240, 206, 91], [220, 105, 57]]
    : [[34, 137, 170], [72, 177, 139], [224, 202, 80], [238, 130, 55], [203, 54, 43]];
  for (let index = 0; index < values.length; index += 1) {
    const normalized = Math.min(1, Math.max(0, ((values[index] ?? min) - min) / range));
    const scaled = normalized * (palette.length - 1);
    const stop = Math.min(palette.length - 2, Math.floor(scaled));
    const mix = scaled - stop;
    const from = palette[stop] ?? palette[0]!;
    const to = palette[stop + 1] ?? palette.at(-1)!;
    const offset = index * 4;
    image.data[offset] = (from[0] ?? 0) + ((to[0] ?? 0) - (from[0] ?? 0)) * mix;
    image.data[offset + 1] = (from[1] ?? 0) + ((to[1] ?? 0) - (from[1] ?? 0)) * mix;
    image.data[offset + 2] = (from[2] ?? 0) + ((to[2] ?? 0) - (from[2] ?? 0)) * mix;
    image.data[offset + 3] = lens === "thermal" ? 158 : 146;
  }
  context.putImageData(image, 0, 0);
}

export function HeatWorld(props: HeatWorldProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const heatCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const pixiRef = useRef<PixiRefs | null>(null);

  useEffect(() => {
    let cancelled = false;
    const host = hostRef.current;
    if (!host) return;

    void (async () => {
      const app = new Application();
      await app.init({ resizeTo: host, antialias: true, backgroundAlpha: 0, resolution: Math.min(2, devicePixelRatio) });
      if (cancelled) {
        app.destroy(true);
        return;
      }
      host.appendChild(app.canvas);
      const [backgroundTexture, sheet] = await Promise.all([
        Assets.load(props.backgroundUrl),
        Assets.load(props.spriteSheetUrl),
      ]);
      const background = new Sprite(backgroundTexture);
      background.width = app.screen.width;
      background.height = app.screen.height;
      app.stage.addChild(background);

      const heatCanvas = document.createElement("canvas");
      heatCanvas.width = props.baseline.grid.w;
      heatCanvas.height = props.baseline.grid.h;
      heatCanvasRef.current = heatCanvas;
      const heatTexture = Texture.from(heatCanvas);
      heatTexture.source.scaleMode = "linear";
      const heatSprite = new Sprite(heatTexture);
      heatSprite.width = app.screen.width;
      heatSprite.height = app.screen.height;
      heatSprite.blendMode = "normal";
      app.stage.addChild(heatSprite);

      const placements = new Container();
      app.stage.addChild(placements);
      const marker = new Graphics();
      app.stage.addChild(marker);
      pixiRef.current = { app, heatTexture, heatSprite, marker, placements, sheet };

      const resize = () => {
        background.width = app.screen.width;
        background.height = app.screen.height;
        heatSprite.width = app.screen.width;
        heatSprite.height = app.screen.height;
      };
      app.renderer.on("resize", resize);
    })();

    return () => {
      cancelled = true;
      const current = pixiRef.current;
      pixiRef.current = null;
      current?.app.destroy(true, { children: true });
    };
  }, [props.backgroundUrl, props.baseline.grid.h, props.baseline.grid.w, props.spriteSheetUrl]);

  useEffect(() => {
    const pixi = pixiRef.current;
    const canvas = heatCanvasRef.current;
    const context = canvas?.getContext("2d");
    if (!pixi || !canvas || !context) return;
    paintHeatmap(context, lensValues(props.baseline, props.field, props.lens), canvas.width, canvas.height, props.lens);
    pixi.heatTexture.source.update();
  }, [props.baseline, props.field, props.lens]);

  useEffect(() => {
    const pixi = pixiRef.current;
    if (!pixi) return;
    pixi.placements.removeChildren().forEach((child) => child.destroy());
    const cellW = pixi.app.screen.width / props.baseline.grid.w;
    const cellH = pixi.app.screen.height / props.baseline.grid.h;
    const sourceW = pixi.sheet.width / 5;
    for (const placement of props.snapshot.placements) {
      const frame = new Rectangle(props.spriteIndexes[placement.tool] * sourceW, 0, sourceW, pixi.sheet.height);
      const texture = new Texture({ source: pixi.sheet.source, frame });
      const sprite = new Sprite(texture);
      sprite.anchor.set(0.5, 0.84);
      sprite.x = (placement.cell % props.baseline.grid.w + 0.5) * cellW;
      sprite.y = (Math.floor(placement.cell / props.baseline.grid.w) + 0.8) * cellH;
      const target = Math.max(24, Math.min(48, cellW * 3.2));
      sprite.width = target;
      sprite.height = target;
      pixi.placements.addChild(sprite);
    }
  }, [props.baseline.grid.h, props.baseline.grid.w, props.snapshot.placements, props.spriteIndexes]);

  useEffect(() => {
    const pixi = pixiRef.current;
    if (!pixi) return;
    const cellW = pixi.app.screen.width / props.baseline.grid.w;
    const cellH = pixi.app.screen.height / props.baseline.grid.h;
    const x = (props.selectedCell % props.baseline.grid.w) * cellW;
    const y = Math.floor(props.selectedCell / props.baseline.grid.w) * cellH;
    pixi.marker.clear().rect(x, y, cellW, cellH).stroke({ width: 2, color: 0xffffff, alpha: 0.95 });
  }, [props.baseline.grid.h, props.baseline.grid.w, props.selectedCell, props.snapshot]);

  const eventCell = useCallback(
    (event: React.PointerEvent<HTMLDivElement> | React.MouseEvent<HTMLDivElement>): number => {
      const bounds = event.currentTarget.getBoundingClientRect();
      const x = Math.min(props.baseline.grid.w - 1, Math.max(0, Math.floor(((event.clientX - bounds.left) / bounds.width) * props.baseline.grid.w)));
      const y = Math.min(props.baseline.grid.h - 1, Math.max(0, Math.floor(((event.clientY - bounds.top) / bounds.height) * props.baseline.grid.h)));
      return y * props.baseline.grid.w + x;
    },
    [props.baseline.grid.h, props.baseline.grid.w],
  );

  return (
    <div
      ref={hostRef}
      className="heat-world"
      aria-label="Interactive urban heat map"
      onPointerMove={(event) => props.onHover(eventCell(event))}
      onPointerLeave={() => props.onHover(null)}
      onClick={(event) => {
        const cell = eventCell(event);
        props.onSelect(cell);
        if (props.activeTool) props.onCommit(props.activeTool, cell);
      }}
    />
  );
}
