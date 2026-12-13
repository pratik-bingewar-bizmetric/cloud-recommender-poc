"use client";

import React, { useCallback, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronRight, Folder, Search } from "lucide-react";
import { HierarchyNode, filterTree } from "@/lib/resourceHierarchy";

export interface ResourceHierarchyTreeProps {
  root: HierarchyNode;
  selectedId: string;
  onSelect: (node: HierarchyNode) => void;
  searchPlaceholder?: string;
}

interface Row {
  node: HierarchyNode;
  depth: number;
}

/**
 * Accessible WAI-ARIA tree: roving tabindex, Up/Down move, Right expands (or enters), Left collapses
 * (or goes to the parent), Enter/Space selects. Counts are shown per node. Search keeps matching
 * branches and expands them.
 */
export const ResourceHierarchyTree: React.FC<ResourceHierarchyTreeProps> = ({
  root,
  selectedId,
  onSelect,
  searchPlaceholder = "Search hierarchy…",
}) => {
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [focusId, setFocusId] = useState<string>(root.id);
  const itemRefs = useRef<Map<string, HTMLDivElement>>(new Map());

  const tree = useMemo(() => filterTree(root, query), [root, query]);
  const searching = query.trim().length > 0;

  const rows = useMemo(() => {
    const out: Row[] = [];
    const walk = (n: HierarchyNode, depth: number) => {
      out.push({ node: n, depth });
      const open = searching || !collapsed.has(n.id);
      if (open) n.children.forEach((c) => walk(c, depth + 1));
    };
    walk(tree, 0);
    return out;
  }, [tree, collapsed, searching]);

  const parentOf = useCallback(
    (id: string): HierarchyNode | null => {
      const find = (n: HierarchyNode): HierarchyNode | null => {
        for (const c of n.children) {
          if (c.id === id) return n;
          const f = find(c);
          if (f) return f;
        }
        return null;
      };
      return find(tree);
    },
    [tree]
  );

  const focusRow = (id: string) => {
    setFocusId(id);
    requestAnimationFrame(() => itemRefs.current.get(id)?.focus());
  };

  const toggle = (id: string, open?: boolean) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      const isOpen = !next.has(id);
      if (open === undefined ? isOpen : !open) next.add(id);
      else next.delete(id);
      return next;
    });

  const expandAll = () => setCollapsed(new Set());
  const collapseAll = () => setCollapsed(new Set(tree.children.length ? [tree.id, ...allIds(tree)] : []));

  const onKeyDown = (e: React.KeyboardEvent, i: number) => {
    const { node } = rows[i];
    const hasKids = node.children.length > 0;
    const isOpen = searching || !collapsed.has(node.id);
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        if (rows[i + 1]) focusRow(rows[i + 1].node.id);
        break;
      case "ArrowUp":
        e.preventDefault();
        if (rows[i - 1]) focusRow(rows[i - 1].node.id);
        break;
      case "ArrowRight":
        e.preventDefault();
        if (hasKids && !isOpen) toggle(node.id, true);
        else if (hasKids && rows[i + 1]) focusRow(rows[i + 1].node.id);
        break;
      case "ArrowLeft":
        e.preventDefault();
        if (hasKids && isOpen && !searching) toggle(node.id, false);
        else {
          const p = parentOf(node.id);
          if (p) focusRow(p.id);
        }
        break;
      case "Home":
        e.preventDefault();
        focusRow(rows[0].node.id);
        break;
      case "End":
        e.preventDefault();
        focusRow(rows[rows.length - 1].node.id);
        break;
      case "Enter":
      case " ":
        e.preventDefault();
        onSelect(node);
        break;
    }
  };

  return (
    <div className="space-y-3" data-testid="resource-hierarchy-tree">
      <label className="relative block">
        <span className="sr-only">Search hierarchy</span>
        <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" aria-hidden="true" />
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={searchPlaceholder}
          className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 bg-white text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
        />
      </label>
      <div className="flex items-center gap-3 text-xs">
        <button type="button" onClick={expandAll} className="font-semibold text-brand-700 hover:underline">
          Expand all
        </button>
        <button type="button" onClick={collapseAll} className="font-semibold text-slate-600 hover:underline">
          Collapse all
        </button>
      </div>
      <div role="tree" aria-label="Resource hierarchy" className="space-y-0.5">
        {rows.map(({ node, depth }, i) => {
          const hasKids = node.children.length > 0;
          const isOpen = searching || !collapsed.has(node.id);
          const selected = node.id === selectedId;
          return (
            <div
              key={node.id}
              ref={(el) => {
                if (el) itemRefs.current.set(node.id, el);
              }}
              role="treeitem"
              aria-level={depth + 1}
              aria-expanded={hasKids ? isOpen : undefined}
              aria-selected={selected}
              tabIndex={node.id === (rows.some((r) => r.node.id === focusId) ? focusId : rows[0]?.node.id) ? 0 : -1}
              data-testid="hierarchy-node"
              data-node-id={node.id}
              data-selected={selected}
              onKeyDown={(e) => onKeyDown(e, i)}
              onFocus={() => setFocusId(node.id)}
              onClick={() => onSelect(node)}
              style={{ paddingLeft: 8 + depth * 16 }}
              className={`flex items-center gap-1.5 pr-2 py-1.5 rounded-lg cursor-pointer text-sm focus-visible:outline-2 focus-visible:outline-brand-600 ${
                selected ? "bg-brand-50 text-brand-800 font-semibold" : "text-slate-700 hover:bg-slate-50"
              }`}
            >
              {hasKids ? (
                <button
                  type="button"
                  tabIndex={-1}
                  aria-label={`${isOpen ? "Collapse" : "Expand"} ${node.label}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    toggle(node.id);
                  }}
                  className="p-0.5 rounded hover:bg-slate-200/70 text-slate-500"
                >
                  {isOpen ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
                </button>
              ) : (
                <span className="w-5" aria-hidden="true" />
              )}
              <Folder className={`w-4 h-4 shrink-0 ${node.kind === "unassigned" ? "text-amber-500" : "text-bm-teal"}`} aria-hidden="true" />
              <span className="truncate flex-1">{node.label}</span>
              <span className="text-xs tabular-nums text-slate-500 bg-slate-100 rounded-full px-2 py-0.5" data-testid="node-count">
                {node.count}
              </span>
            </div>
          );
        })}
        {rows.length === 1 && rows[0].node.children.length === 0 && root.children.length > 0 && (
          <p className="text-xs text-slate-500 px-2 py-2">No hierarchy node matches “{query}”.</p>
        )}
      </div>
    </div>
  );
};

function allIds(n: HierarchyNode): string[] {
  return n.children.flatMap((c) => [c.id, ...allIds(c)]);
}
