<template>
  <!-- 붓 하이라이트 가장자리를 거칠게 만드는 필터 (.brush) -->
  <svg width="0" height="0" style="position:absolute" aria-hidden="true">
    <filter id="rough"><feTurbulence type="fractalNoise" baseFrequency=".035" numOctaves="2" seed="3" /><feDisplacementMap in="SourceGraphic" scale="9" /></filter>
  </svg>
  <RouterView />
</template>
