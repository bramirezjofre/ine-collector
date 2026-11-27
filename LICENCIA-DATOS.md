# Licencia y atribucion de los datos

Los datos que este proyecto recolecta son **estadisticas publicas** del
Instituto Nacional de Estadisticas de Chile (INE).

- Portal: <https://www.ine.gob.cl/> (el dominio `ine.cl` redirige aqui).
- Banco de Datos: <https://bancodatosene.ine.cl/>
- Terminos de uso y licencia de datos abiertos:
  <https://www.ine.gob.cl/terminos-de-uso-y-licencia-de-datos-abiertos>

## Licencia del contenido del INE

**Creative Commons Reconocimiento-CompartirIgual 4.0 (CC BY-SA 4.0)**.

La seccion "Del libre uso de la informacion del INE o licencia de datos abiertos"
de los terminos declara que no hay restricciones adicionales y que no puede
aplicarse ninguna medida tecnica que restrinja lo que la licencia permite.

## Obligaciones que si quedan

1. **Reconocer** la autoria del INE, incluir un enlace a la licencia e **indicar
   si se realizaron cambios**.
2. **CompartirIgual**: si se remezcla o transforma, difundir la contribucion bajo
   la misma licencia.
3. No usar la informacion en forma que contradiga la legislacion vigente.

## Que hace este collector

Descarga los grids del Banco de Datos y los guarda **sin alterar sus valores**.
Agrega metadatos de procedencia: URL, parametros de la consulta, sha256 del
contenido, fecha de descarga y nota de transformacion. Esa nota vive en la tabla
`fetches` de la base y en la columna `meta.clave='licencia'`.

Exportaciones: incluir la atribucion
`Datos: Instituto Nacional de Estadisticas (INE), licencia CC BY-SA 4.0.`
y el enlace a la licencia.

## Licencia del codigo

El codigo de este repositorio es de Bernardino Ramirez (MIT salvo que se
indique otra cosa). La licencia de los **datos** es la del INE, independiente
del codigo.
