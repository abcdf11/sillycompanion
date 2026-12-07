import { Suspense, lazy } from 'react';
import { LayeredRenderer } from './LayeredRenderer';
import { SpriteRenderer } from './SpriteRenderer';
import type { AvatarRendererProps } from './types';

export type { AlphaMask, AvatarDefinition, AvatarMotion, AvatarPack, AvatarRendererProps, SpriteAnimationClip } from './types';
export { avatarPackSchema } from './types';

const LazyLive2DRenderer = lazy(() => import('./Live2DRenderer'));
const LazyVrmRenderer = lazy(() => import('./VrmRenderer'));

export function AvatarRenderer(props: AvatarRendererProps) {
  const { definition } = props;
  if (definition.kind === 'layered') {
    return <LayeredRenderer {...props} definition={definition}/>;
  }
  if (definition.kind === 'sprite') {
    return <SpriteRenderer {...props} definition={definition}/>;
  }
  if (definition.kind === 'live2d') {
    return (
      <Suspense fallback={<div className="avatar-canvas" aria-label="Loading Live2D avatar"/>}>
        <LazyLive2DRenderer {...props} definition={definition}/>
      </Suspense>
    );
  }
  return (
    <Suspense fallback={<div className="avatar-canvas" aria-label="Loading 3D VRM avatar"/>}>
      <LazyVrmRenderer {...props} definition={definition}/>
    </Suspense>
  );
}
